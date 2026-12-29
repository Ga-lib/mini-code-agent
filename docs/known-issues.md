# Known issues

- Only the first 6,000 characters of an issue and 6,000 characters of its first 20 comments are read.
- Images and attached files in an issue are not read.
- A follow-up message after an issue fix starts a normal turn, so that pull request will not link the issue.
  Paste the link again, with your note after it.
- A misleading issue can still lead the model to propose a bad edit. The diff review is the last check.
- Demo request counts reset when the free server restarts.
