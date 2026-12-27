# Your account

## Log in
Press `l`. The app asks the repository which ways it has:

- **Password or LDAP:** type them in the app.
- **Shibboleth, OpenID Connect, ORCID or SAML:** a browser window opens at the site that knows you, and closes when you are
  done. Your password goes only to that site. This needs one more part, which uses the Chrome that is on your computer:

```
pipx install --force "dspace-tui[browser]"
```

The app warns you when the address is `http` and not `https`, because others on the way could read your password.

## What you may do
![An account](account.png)

Press `l` again to see your groups and what you may do in the whole site. The repository decides that, not the app: a tab or
key that you may not use is not there.

In repositories that have them, **[Your researcher profile](integrations.md#your-researcher-profile)** is there too, with what
goes from it to ORCID.

## Change your account
![An account to change](me.png)

Press `l` and choose **Your account**. Press `enter` on your name, your phone or the language of the emails to change it, and
`p` for a new password. The password is only there when it is one of the repository, and not of your institution. Only an
administrator changes the email.

The **user agreement** is there too, to read and to accept.

## Emails about what is new
The repository can send you an email with the new items of a community or a collection. Press `w` on it in the tree, and choose
every day, every week or every month. **Your account** has the list of what you watch, where `enter` changes how often and `del`
stops the emails.

## Act as someone else
Administrators can use the app as another person, to see what that person sees, to test or to do something for them. Press `l`
and choose **Act as someone else**, or press `o` in the page of the person, in **Administration > People**.

![Acting as someone else](acting.png)

Their name stays at the top with the way back, and the tabs, the keys and the submissions are theirs. It is not a rehearsal:
what you submit, review, change or delete is saved in the repository as done by them. Press `ctrl+b` to go back to be you.

The option is only there when the repository allows it, with `webui.user.assumelogin` in its configuration, and nobody can act
as another administrator. Nothing in the app needs it: with your own account you have everything that you may do.

## Log out
Press `l` and choose one:

- **Log out here:** the app forgets the login. The web interface stays logged in.
- **Log out everywhere:** DSpace ends every session of the account, in every browser and program.

## What the app keeps
The addresses of the repositories that you used, and the theme. Your password and your login are never written to the disk, so
you log in again each time that you open the app.

A login also runs out by itself, after a time that the repository chooses. The app says so and goes on without it. What you
were writing stays on the screen: log in and save it again.
