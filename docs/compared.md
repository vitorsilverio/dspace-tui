# Compared with the web interface

Everything that the web interface of DSpace can do has a place in this app, or a reason not to have one. Each
week a check looks for what is new there. This is the comparison with
[dspace-angular 10.x](https://github.com/DSpace/dspace-angular/tree/3347e5798214c21b1a06232c521fc3493665a2e5).

What you see also depends on your repository, and on what your account may do.

## What is here
| In the web interface | Here |
| --- | --- |
| Home page, with the recent submissions | Home |
| Search, with filters and sorting | Search |
| Search for a value in a field, such as a title that starts with a word | f, in the search |
| Search that also finds communities and collections | w, in the search |
| Browse everything by author, subject, title, date and the other indexes | b, on the home page, in the search and in the tree |
| Communities and collections, as a tree and each on its page | Communities |
| The page of an item, with its files, versions, related items and state | Enter, on any item |
| Open something by its handle, DOI or uuid | g |
| Download a file | d, on an item |
| Ask for a copy of a file that is closed | enter, on a file of an item |
| Visits and downloads of the site, a community, a collection or an item | t |
| The alert for everyone, at the top | Home |
| Log in and out, with a password, LDAP, Shibboleth, OpenID Connect, ORCID or SAML | l |
| Act as someone else | l, or o in the page of a person |
| Change your name, phone, language and password | l > Your account |
| Your researcher profile, with what goes to ORCID | l > Your researcher profile |
| Connect your profile with ORCID | l > Your researcher profile |
| Emails about what is new in a community or a collection | w, in the tree, and l > Your account |
| Send a message to who takes care of the repository | i, on the home page |
| Read the privacy statement and the user agreement, and accept it | i, on the home page |
| Your submissions and reviews | My DSpace |
| Start, fill in, send and delete a submission | My DSpace |
| Fields of a submission with other fields inside | My DSpace |
| Move a submission to another collection | m, in the submission |
| Choose the address of an item, and see the policy of a journal, in a submission | My DSpace |
| Start a submission from another service | i, in My DSpace |
| Take, approve, reject, rate, edit and give back a review | My DSpace |
| The submissions and reviews of everyone | Administration > Waiting submissions |
| Let a group follow or change the submission of someone | Administration > Waiting submissions > e |
| Create, edit and delete communities and collections, with their logos | e, or a in the tree |
| The roles of a community or a collection | e > Who does what |
| What new items of a collection start with | e, on a collection |
| Copy the items of another repository to a collection | e, on a collection |
| Show an item in other collections | e, on the item or the collection |
| Edit the metadata of an item | e, on the item |
| Who can see each value of the metadata | v, in the metadata of the item |
| Edit an item with the form of a submission | e, on the item |
| The files of an item: add, describe, order, move and delete | e, on the item |
| Put a new file in the place of another | enter, on a file of the item |
| Permissions of each thing | e |
| Who can open the files of an item, or of a whole collection or community | e |
| The same for the items that you mark in a search | e, in the search |
| Relate an item to people, projects and others | e, on the item |
| The versions of an item | v, on the item |
| Withdraw, reinstate, hide, show, move and delete an item, and give it a DOI | e, on the item |
| Keep what related items show of an item that you delete | e, on the item |
| Ask an administrator to withdraw or reinstate an item | e, on the item |
| People and groups | Administration > People, Groups |
| Metadata fields and schemas, and file formats | Administration > Metadata fields, Metadata schemas, File formats |
| Every item, also the withdrawn and the hidden ones | Search, and Administration > Withdrawn or hidden |
| Import and export metadata and items | e, and Administration > Processes |
| Export what a search finds to a spreadsheet | e, in the search |
| Curation tasks | e, and Administration > Processes |
| Processes | Administration > Processes |
| Health of the server | Administration > Health |
| Write the alert for everyone | Administration > Alert for everyone |
| What was done to the content, and by whom | Administration > Audit |
| Reports of collections and items | Administration > Reports |
| Edit the texts of the home page and of the other pages | Administration > Texts of the site |
| Edit the user agreement, and ask everyone to accept it again | Administration > Texts of the site |
| Quality assurance, and publications that may be of a researcher | Administration > Quality assurance, Suggested publications |
| Services and messages of COAR Notify | Administration > Notify services, Notify messages |

## What stays out
| In the web interface | Why |
| --- | --- |
| Pages that open from a link in an email: a new account, a new password, and answers to who asked for a copy | The app can't answer links. They open the web interface. Administrators create people, and send them the email for a new password, in Administration > People. |
| A map of where the items are about | A terminal has no maps. The coordinates are in the metadata of each item. |
| Video, sound and zoom into images | A terminal shows only the thumbnail. The file can be downloaded, and o opens the page in the browser. |
| Buttons to share in social networks, and feeds for news readers | They are for a browser. y copies the address of an item. |
| Other languages | The app is only in English. |
| Settings for who uses a screen reader, and the warning before a login runs out | They change how the web pages behave. A terminal is text already, and the app renews the login by itself. |
| A page about COAR Notify for other systems | It has nothing about this repository but the address of its inbox. |
| Old addresses and pages of errors | There are no addresses here. |
| Parts that the pages are made of | There is nothing to do in them. |
