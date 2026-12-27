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

## Submissions that wait
Administrators of the repository see what waits for everyone, and for how long. Press `5` and choose **Waiting submissions**,
or press `e` on a collection of the tree and choose **What waits to enter it**.

![The submissions that wait](waiting.png)

It has what is in the review and what nobody finished. The time counts from the last change, because DSpace doesn't keep when
each step started, and a new reviewer is a change too. Each page has its oldest ones first. At the left side, narrow it to the
ones that wait for more than a year, for example, or to the ones of a submitter.

Press `space` to mark some, or `a` to mark all of the page. Then `e` has what you can do with them, or only with the one under
the cursor when there are no marks:

| In the menu | What happens |
| --- | --- |
| Return to the other reviewers | The person who took the review doesn't have it any more, and someone of the group can take it |
| Give to a reviewer | It is in the reviews of the person that you choose, as if they had taken it |
| Take for yourself | In the place of the one before, on servers where nobody can act as someone else |
| Send back to the submitter | It goes back to their unfinished submissions, with what the reviewers changed |
| Who follows it | The groups that see a submission before it is sent. `a` adds one, which can only see it or change it too |
| Delete | Deletes it with its files, after another question |

`d` saves the marked ones, or everything that the filters let in, to a CSV file in your downloads folder. It has the step, who
has each one and the email of the submitter, so you can write to them.

To give a review to someone else, the server needs `webui.user.assumelogin = true`. DSpace never lets anyone act as another
administrator. The list needs DSpace 7.5 or later.
