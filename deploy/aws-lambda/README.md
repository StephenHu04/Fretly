# Fretly on AWS Lambda

The deploy chosen in decision 044. The API runs as a container image on Lambda,
reached through a function URL. Jobs are kept in DynamoDB, and recordings go
straight to S3. The site is served from S3 through CloudFront. Decision 047
covers how it's set up. Everything is in `us-east-2`.

| Resource | Name | What it's for |
|---|---|---|
| IAM OIDC provider | `token.actions.githubusercontent.com` | Lets GitHub Actions sign in to AWS with short-lived tokens, so no keys are stored |
| IAM role | `fretly-github-push` | Used by CI's `publish` job. It may push to `fretly-api` in ECR and nothing else, and only from `main` of this repository |
| ECR repository | `fretly-api` | The Lambda images, tagged by commit. Only the last 3 are kept (`ecr-lifecycle.json`) |
| DynamoDB table | `fretly-jobs` | Jobs, the result cache and the corrections tally, with provisioned capacity 10/10 inside the free tier. Jobs expire after 7 days through TTL |
| S3 bucket | `fretly-lambda-<random>` | `recordings/`, deleted after 7 days, and `uploads/`, deleted after 1 day if never claimed. Private; CORS allows only the site |
| IAM role | `fretly-lambda` | The function's own role: the table, the bucket's two folders, invoking itself, and its logs (`lambda-policy.json`) |
| Log group | `/aws/lambda/fretly-api` | The function's logs, kept 14 days |
| Lambda function | `fretly-api` | The API. 2 GB of memory, a 300 s timeout, no retries for the job invocations |
| Function URL | on `fretly-api` | HTTPS for the API, with no sign-in. It gets two permissions, both limited to the URL |
| S3 bucket | `fretly-site-<random>` | The built site. Private; only CloudFront reads it |
| CloudFront distribution | "Fretly web app" | Serves the site over HTTPS. A CloudFront Function (`site-rewrite.js`) maps `/job` to `job.html` |

**Cost.** Lambda and DynamoDB stay inside their free allowances, which don't
expire. ECR is free up to 500 MB for a new account's first year, then about
$0.10 per GB a month. CloudFront and S3 are free or cents at this use. None of
this depends on the trial credits.

## Setting it up, once

Ask before each step (CLAUDE.md). Run the steps in Git Bash from the
repository's root, with the AWS CLI signed in. The files here use placeholders
(`ACCOUNT`, `REPO`, `BUCKET` and others), and `sed` fills them in when a
command runs. The real values are never written into the repository.

```bash
export AWS_DEFAULT_REGION=us-east-2 MSYS_NO_PATHCONV=1
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
# GitHub names the repository with its numeric IDs: owner@<id>/name@<id> (see below).
REPO=$(curl -s https://api.github.com/repos/$(git remote get-url origin | sed -E 's#.*github.com[/:]##; s#\.git$##') \
  | python -c "import json,sys; r=json.load(sys.stdin); print(f\"{r['owner']['login']}@{r['owner']['id']}/{r['name']}@{r['id']}\")")
fill() { sed "s#ACCOUNT#$ACCOUNT#g; s#REPO#$REPO#g; s#SITE_BUCKET#$SITE_BUCKET#g; s#BUCKET#$BUCKET#g; s#DISTRIBUTION#$DISTRIBUTION#g; s#SITE#$SITE#g; s#OAC#$OAC#g; s#FUNCTION_ARN#$FUNCTION_ARN#g" "$1"; }
```

### 1. GitHub can push images

```bash
aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com \
  --client-id-list sts.amazonaws.com
aws iam create-role --role-name fretly-github-push \
  --assume-role-policy-document "$(fill deploy/aws-lambda/trust-github.json)"
aws iam put-role-policy --role-name fretly-github-push --policy-name push-fretly-api \
  --policy-document "$(fill deploy/aws-lambda/github-push-policy.json)"
aws ecr create-repository --repository-name fretly-api --image-tag-mutability IMMUTABLE \
  --image-scanning-configuration scanOnPush=true
aws ecr put-lifecycle-policy --repository-name fretly-api \
  --lifecycle-policy-text file://deploy/aws-lambda/ecr-lifecycle.json
aws iam get-role --role-name fretly-github-push --query Role.Arn --output text
```

GitHub's sign-in names the repository as `repo:owner@<id>/name@<id>:ref:refs/heads/main`,
with the numeric IDs of the owner and the repository, so a new repository with
the same name can't use the role. The trust must match it exactly. If
GitHub's sign-in is refused, AWS's log shows what GitHub sent:
`aws cloudtrail lookup-events --lookup-attributes AttributeKey=EventName,AttributeValue=AssumeRoleWithWebIdentity --max-results 1`
(its `userIdentity.userName`). Put that in the trust with
`aws iam update-assume-role-policy`.

On GitHub, open the repository's **Settings**, then **Secrets and variables**,
then **Actions**, and choose **New repository secret**. Name it `AWS_ROLE_ARN`
and paste the ARN printed by the last command. The next push to `main` then
pushes `fretly-api:<commit>`, once the `lambda` job has passed. To push without
new code, run the workflow again from the Actions tab.

### 2. The table and the recordings bucket

```bash
(cd backend && .venv/Scripts/python -c "import boto3; from app.dynamo_jobs import create_table; create_table(boto3.client('dynamodb'), 'fretly-jobs')")
BUCKET=fretly-lambda-$(openssl rand -hex 5)
aws s3api create-bucket --bucket $BUCKET --create-bucket-configuration LocationConstraint=us-east-2
aws s3api put-public-access-block --bucket $BUCKET --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-lifecycle-configuration --bucket $BUCKET \
  --lifecycle-configuration file://deploy/aws-lambda/s3-lifecycle.json
```

### 3. The function, then its URL

Step 3a makes the function, with no URL. Only callers with IAM permission can
invoke it, so it can be tested directly, with `aws lambda invoke`, before
anyone else can reach it. Step 3b adds the URL.

`IMAGE` is the commit that CI pushed, from the `publish` job's summary.

```bash
aws iam create-role --role-name fretly-lambda --assume-role-policy-document file://deploy/aws-lambda/trust-lambda.json
aws iam put-role-policy --role-name fretly-lambda --policy-name fretly-api \
  --policy-document "$(fill deploy/aws-lambda/lambda-policy.json)"
aws logs create-log-group --log-group-name /aws/lambda/fretly-api
aws logs put-retention-policy --log-group-name /aws/lambda/fretly-api --retention-in-days 14
IMAGE=<commit>
aws lambda create-function --function-name fretly-api --package-type Image \
  --code ImageUri=$ACCOUNT.dkr.ecr.us-east-2.amazonaws.com/fretly-api:$IMAGE \
  --role arn:aws:iam::$ACCOUNT:role/fretly-lambda --architectures x86_64 \
  --memory-size 2048 --timeout 300 \
  --environment "Variables={FRETLY_DYNAMODB_TABLE=fretly-jobs,FRETLY_S3_BUCKET=$BUCKET,FRETLY_UPLOADS=s3}"
# A job that crashed would crash again, and the job is already marked failed: no retries.
aws lambda put-function-event-invoke-config --function-name fretly-api --maximum-retry-attempts 0
# 3b: the public URL.
aws lambda create-function-url-config --function-name fretly-api --auth-type NONE
aws lambda add-permission --function-name fretly-api --statement-id url \
  --action lambda:InvokeFunctionUrl --principal "*" --function-url-auth-type NONE
# Since October 2025 a URL also needs InvokeFunction. Keep --invoked-via-function-url:
# without it, anyone could invoke the function directly and start jobs.
aws lambda add-permission --function-name fretly-api --statement-id url-invoke \
  --action lambda:InvokeFunction --principal "*" --invoked-via-function-url
API=$(aws lambda get-function-url-config --function-name fretly-api --query FunctionUrl --output text)
curl -s ${API}api/health   # {"status":"ok",...,"model_loads":"on_demand","uploads":"s3"}
```

### 4. The site

```bash
SITE_BUCKET=fretly-site-$(openssl rand -hex 5)
aws s3api create-bucket --bucket $SITE_BUCKET --create-bucket-configuration LocationConstraint=us-east-2
aws s3api put-public-access-block --bucket $SITE_BUCKET --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
OAC=$(aws cloudfront create-origin-access-control --query OriginAccessControl.Id --output text \
  --origin-access-control-config Name=fretly-site,SigningProtocol=sigv4,SigningBehavior=always,OriginAccessControlOriginType=s3)
aws cloudfront create-function --name fretly-site-rewrite --function-code fileb://deploy/aws-lambda/site-rewrite.js \
  --function-config Comment="/job to job.html",Runtime=cloudfront-js-2.0
ETAG=$(aws cloudfront describe-function --name fretly-site-rewrite --query ETag --output text)
FUNCTION_ARN=$(aws cloudfront publish-function --name fretly-site-rewrite --if-match $ETAG \
  --query FunctionSummary.FunctionMetadata.FunctionARN --output text)
DISTRIBUTION=$(aws cloudfront create-distribution --distribution-config "$(fill deploy/aws-lambda/cloudfront.json)" \
  --query Distribution.Id --output text)
aws s3api put-bucket-policy --bucket $SITE_BUCKET --policy "$(fill deploy/aws-lambda/site-bucket-policy.json)"
SITE=https://$(aws cloudfront get-distribution --id $DISTRIBUTION --query Distribution.DomainName --output text)
```

### 5. Let the site call the API, then upload it

```bash
aws lambda update-function-configuration --function-name fretly-api \
  --environment "Variables={FRETLY_DYNAMODB_TABLE=fretly-jobs,FRETLY_S3_BUCKET=$BUCKET,FRETLY_UPLOADS=s3,FRETLY_CORS_ORIGINS=$SITE}"
aws s3api put-bucket-cors --bucket $BUCKET --cors-configuration "$(fill deploy/aws-lambda/s3-cors.json)"
(cd frontend && NEXT_PUBLIC_API_URL=$API npm run build)
aws s3 sync frontend/out s3://$SITE_BUCKET --delete
aws cloudfront create-invalidation --distribution-id $DISTRIBUTION --paths "/*"
echo $SITE
```

CloudFront takes a few minutes to deploy a new distribution.

## Updating

- **The API:** a push to `main` builds and pushes the image. To use it:
  `aws lambda update-function-code --function-name fretly-api --image-uri $ACCOUNT.dkr.ecr.us-east-2.amazonaws.com/fretly-api:<commit>`.
  Lambda caches a new image the first time it runs it, so that first job is
  slower than later ones.
- **The site:** run step 5's last three commands. A `/*` invalidation counts
  as one path, and 1,000 paths a month are free.

## Logs

```bash
aws logs tail /aws/lambda/fretly-api --since 1h
```
