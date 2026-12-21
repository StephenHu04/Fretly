# Practice deploy: one EC2 instance (decision 033)

The backend's Docker image on one `t3.small` in `us-east-2`, reachable on
port 80 from one IP address only. For trying the API on AWS before
milestone 4.4 adds persistence, limits and cleanup. It isn't meant to be
public yet.

| Resource | Name | What it's for |
|---|---|---|
| EC2 instance | tag `Name=fretly-api` | Amazon Linux 2023, 2 GB memory, 20 GB disk, Docker |
| Security group | `fretly-api` | HTTP (port 80) from the owner's IP only; no SSH |
| IAM role and instance profile | `fretly-ec2` | `AmazonSSMManagedInstanceCore`, so Systems Manager can run commands on it |
| S3 bucket | `fretly-recordings-<random>` | Uploaded recordings, private, deleted after 7 days (decision 036). The `fretly-ec2` role can use only its `recordings/` folder |
| EventBridge schedule | `fretly-nightly-stop` | Stops the instance every night at 23:59 Pacific time (`America/Los_Angeles`, so it follows daylight saving) |
| IAM role | `fretly-nightly-stop` | Lets the schedule stop instances tagged `Name=fretly-api`, and nothing else (`scheduler-stop-policy.json`) |

Everything is tagged `Project=fretly`. `user-data.sh` sets up the instance
on first boot; `update.sh` redeploys the latest `main`.

Rough cost in `us-east-2` (not checked against current prices): about
$20 a month running (instance, public IPv4, disk), about $1.60 a month
stopped (disk only).

## Creating it

These are the commands that made it on 2026-12-19.

```bash
export AWS_REGION=us-east-2 MSYS_NO_PATHCONV=1
VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query "Vpcs[0].VpcId" --output text)
SG=$(aws ec2 create-security-group --group-name fretly-api --description "Fretly API - HTTP from the owner IP only" \
  --vpc-id $VPC --query GroupId --output text)
aws ec2 authorize-security-group-ingress --group-id $SG --protocol tcp --port 80 \
  --cidr $(curl -s https://checkip.amazonaws.com)/32

aws iam create-role --role-name fretly-ec2 --assume-role-policy-document file://deploy/aws-ec2/trust-ec2.json
aws iam attach-role-policy --role-name fretly-ec2 --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam create-instance-profile --instance-profile-name fretly-ec2
aws iam add-role-to-instance-profile --instance-profile-name fretly-ec2 --role-name fretly-ec2

AMI=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
  --query Parameter.Value --output text)
aws ec2 run-instances --image-id $AMI --instance-type t3.small --security-group-ids $SG \
  --iam-instance-profile Name=fretly-ec2 --user-data file://deploy/aws-ec2/user-data.sh \
  --block-device-mappings "DeviceName=/dev/xvda,Ebs={VolumeSize=20,VolumeType=gp3,DeleteOnTermination=true}" \
  --metadata-options HttpTokens=required,HttpEndpoint=enabled \
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=fretly-api},{Key=Project,Value=fretly}]"
```

The bucket for recordings, and telling the server to use it (`$ID` as under
[Commands](#commands)):

```bash
BUCKET=fretly-recordings-$(openssl rand -hex 5)
aws s3api create-bucket --bucket $BUCKET --create-bucket-configuration LocationConstraint=us-east-2
aws s3api put-public-access-block --bucket $BUCKET --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-lifecycle-configuration --bucket $BUCKET \
  --lifecycle-configuration file://deploy/aws-ec2/s3-lifecycle.json
aws iam put-role-policy --role-name fretly-ec2 --policy-name recordings-bucket \
  --policy-document "$(sed "s/BUCKET/$BUCKET/" deploy/aws-ec2/s3-policy.json)"

aws ssm send-command --instance-ids $ID --document-name AWS-RunShellScript --parameters \
  "commands=[\"echo FRETLY_S3_BUCKET=$BUCKET > /etc/fretly.env\",\"echo AWS_DEFAULT_REGION=us-east-2 >> /etc/fretly.env\"]"
```

Then deploy (below): the settings are read when the container is created.

The nightly stop:

```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
aws iam create-role --role-name fretly-nightly-stop --assume-role-policy-document \
  "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Principal\":{\"Service\":\"scheduler.amazonaws.com\"},\"Action\":\"sts:AssumeRole\",\"Condition\":{\"StringEquals\":{\"aws:SourceAccount\":\"$ACCOUNT\"}}}]}"
aws iam put-role-policy --role-name fretly-nightly-stop --policy-name stop-fretly-api \
  --policy-document file://deploy/aws-ec2/scheduler-stop-policy.json
aws scheduler create-schedule --name fretly-nightly-stop \
  --schedule-expression "cron(59 23 * * ? *)" --schedule-expression-timezone America/Los_Angeles \
  --flexible-time-window Mode=OFF \
  --target "{\"Arn\":\"arn:aws:scheduler:::aws-sdk:ec2:stopInstances\",\"RoleArn\":\"arn:aws:iam::$ACCOUNT:role/fretly-nightly-stop\",\"Input\":\"{\\\"InstanceIds\\\":[\\\"$ID\\\"]}\"}"
```

The schedule names the instance ID, so a replacement instance needs the
schedule updated (`aws scheduler update-schedule`, same arguments).

The first boot takes several minutes: installing Docker, then building the
image (TensorFlow is a large download).

## Commands

Run from the repository root in Git Bash, with the AWS CLI set to
`us-east-2`. `MSYS_NO_PATHCONV=1` stops Git Bash turning `/aws/...` and
`/opt/...` into Windows paths.

```bash
ID=$(aws ec2 describe-instances --filters Name=tag:Name,Values=fretly-api \
  Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query "Reservations[0].Instances[0].InstanceId" --output text)

# State and address (the address changes after every stop and start)
aws ec2 describe-instances --instance-ids $ID \
  --query "Reservations[0].Instances[0].[State.Name,PublicIpAddress]" --output text

# Check it end to end
python backend/scripts/smoke_test_api.py http://<address>

# Stop when not in use (it also stops itself at 23:59 Pacific); start again later
# (the API comes back by itself)
aws ec2 stop-instances --instance-ids $ID
aws ec2 start-instances --instance-ids $ID

# Deploy the latest main
MSYS_NO_PATHCONV=1 aws ssm send-command --instance-ids $ID --document-name AWS-RunShellScript \
  --parameters 'commands=["cd /opt/fretly && git fetch --depth 1 origin main && git reset --hard origin/main && bash deploy/aws-ec2/update.sh"]' --query Command.CommandId --output text
aws ssm get-command-invocation --instance-id $ID --command-id <command id> \
  --query "[Status,StandardOutputContent]" --output text

# Server log
MSYS_NO_PATHCONV=1 aws ssm send-command --instance-ids $ID --document-name AWS-RunShellScript \
  --parameters 'commands=["docker logs --tail 50 fretly"]' --query Command.CommandId --output text
```

If your IP address changes, replace the rule:

```bash
SG=$(aws ec2 describe-security-groups --group-names fretly-api --query "SecurityGroups[0].GroupId" --output text)
aws ec2 revoke-security-group-ingress --group-id $SG --protocol tcp --port 80 --cidr <old ip>/32
aws ec2 authorize-security-group-ingress --group-id $SG --protocol tcp --port 80 --cidr $(curl -s https://checkip.amazonaws.com)/32
```

## Removing it all

```bash
aws scheduler delete-schedule --name fretly-nightly-stop
aws iam delete-role-policy --role-name fretly-nightly-stop --policy-name stop-fretly-api
aws iam delete-role --role-name fretly-nightly-stop
aws ec2 terminate-instances --instance-ids $ID   # also deletes its disk
aws ec2 wait instance-terminated --instance-ids $ID
aws ec2 delete-security-group --group-name fretly-api
BUCKET=$(aws s3api list-buckets --query "Buckets[?starts_with(Name,'fretly-recordings-')].Name" --output text)
aws s3 rb s3://$BUCKET --force                   # deletes the recordings in it too
aws iam delete-role-policy --role-name fretly-ec2 --policy-name recordings-bucket
aws iam remove-role-from-instance-profile --instance-profile-name fretly-ec2 --role-name fretly-ec2
aws iam delete-instance-profile --instance-profile-name fretly-ec2
aws iam detach-role-policy --role-name fretly-ec2 --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam delete-role --role-name fretly-ec2
```
