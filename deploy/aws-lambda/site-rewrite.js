// CloudFront Function on viewer requests to the site (decision 047): the static
// export writes job.html for /job, and S3 only finds files by their full name.
function handler(event) {
  var request = event.request;
  var uri = request.uri;
  if (uri.endsWith("/")) {
    request.uri = uri + "index.html";
  } else if (uri.split("/").pop().indexOf(".") === -1) {
    request.uri = uri + ".html";
  }
  return request;
}
