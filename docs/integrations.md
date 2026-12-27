# Other systems

DSpace works with other systems: some say what could be better in the items, some review them, and some have the publications
of your researchers. Each part is here only when the repository has it on. Quality assurance, suggestions and COAR Notify need
DSpace 8 or later.

## Quality assurance
![The abstracts that are missing](quality.png)

OpenAIRE and other services tell the repository what is missing in its items, such as an abstract, an identifier or a project.
In the administration, which opens with `5`, **Quality assurance** has each kind, with how many wait for a decision.

`enter` on a kind shows what the services say and how sure they are, with the most sure ones first. `enter` on one of them
decides:

| Choice | What happens |
| --- | --- |
| Add it to the item | The item changes at once |
| Link the item to a project | You choose one that is in the repository, or DSpace creates it |
| Reject it | It is wrong. The repository doesn't ask about it again |
| Ignore it | It is not wrong, but you don't want it. The repository doesn't ask about it again |

To see only what waits about one item, press `e` on it.

### Ask to withdraw an item
People who can't withdraw an item can ask for it, when the repository lets them. Press `e` on the item, choose **Ask to
withdraw it**, and say why. The request goes to the quality assurance, where an administrator decides. Until then you can take
it back, from the same menu.

## Suggested publications
The repository can look for publications of its researchers in other services. **Suggested publications**, in the
administration, has the researchers with something new. `enter` on a publication starts a submission with what the service
knows about it, or says that it is not theirs, so that it doesn't come back.

You also see the ones that may be yours, in [your profile](#your-researcher-profile).

## Your researcher profile
![A profile that is connected with ORCID](profile.png)

A profile is an item that describes you. Press `l`, and choose **Your researcher profile**. The first time, the app creates it,
or makes yours an item that already has your email. There you choose who sees it, and look at the publications that may be
yours.

### ORCID
ORCID only lets you agree on its own site, so `enter` on **Your ORCID iD** opens it in a window. Log in and agree there. The
window closes by itself, and `del` on the same line disconnects it, when the repository allows that. This needs the same part
as [the login in the browser](account.md#log-in). Then you choose here:

- **What goes to ORCID:** your publications, your projects, and what your profile says about you.
- **When:** by itself from time to time, or only when you send it.

What waits to go is at the end. `enter` sends one, and `del` leaves it out. Nobody else sees this list, not even an
administrator.

## COAR Notify
![A service that reviews articles](notify.png)

With COAR Notify, repositories exchange messages with other systems, for example to ask for a peer review.

- **Notify services** has the systems on the other side. `a` adds one: its name, the inbox where it receives messages, and the
  IP addresses that its own messages come from. Then choose what it can be asked for: when someone asks in a submission, or
  for every new item, if you want only the ones that pass a filter of the repository.
- **Notify messages** has what was sent and received, with the newest ones first. In a message, `a` tries again, such as after
  a failure.

In a submission, **Requests to other services** has what the services do. After the item is in the repository, its page says
what they answered.

## Copy items from another repository
A collection can copy its items from another repository, through OAI-PMH. In the tree, press `e` on the collection and choose
**Copy items from another repository**. Write the address of the OAI-PMH server, and a set if you don't want all of it. DSpace
tries the address before it accepts it.

`n` copies now, and shows how it goes. To copy by itself from time to time, the repository needs `oai.harvester.autoStart =
true`. `del` stops copying, and the items that are there stay.

## DOI
Press `e` on an item, and choose **Give it a DOI**. DSpace registers it later, and the page of the item shows how it is going.
This choice is there when the repository registers DOIs and has `identifiers.item-status.register-doi = true`.
