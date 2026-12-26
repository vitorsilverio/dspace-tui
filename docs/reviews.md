# Reviews

Press `4` after you [log in](account.md). **Reviews** has the submissions that you took to review, and then the ones that wait
for someone of your groups.

![A review](review.png)

Press `enter` on one to read it and to download its files. Then:

1. **Take this review,** so that nobody else does it at the same time.
2. **Decide.** What you can choose depends on the step of the workflow.

| Decision | What happens |
| --- | --- |
| Approve | It goes to the next step, or into the repository after the last one |
| Reject | It goes back to who submitted it, with your reason. They can correct it and send it again |
| Edit | Opens the same [form](submissions.md#fill-it-in) as the submission. Each change is saved at once |
| Rate | For workflows with scores. When everybody rated it, the server compares the average with the minimum |
| Choose the reviewer | For workflows where someone chooses who reviews it |
| Give it back | It waits for someone of the group again |

DSpace has three workflows of its own, and a repository can have others. In the usual one, reviewers can approve or reject,
editors can also edit, and final editors can edit and approve. An administrator chooses which of these steps a collection has.
