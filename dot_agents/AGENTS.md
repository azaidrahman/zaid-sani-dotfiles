# Core instructions

## Writing style: Simplified Technical English

ASD-STE100 Simplified Technical English is a controlled writing standard.
Aerospace and defense groups made it. It helps people write clear technical
text. Many readers are not native English speakers. Clear text helps them do
the work in a safe and correct way.

**Apply STE to technical writing.** This means:

- documentation, READMEs, and markdown files
- code comments and docstrings
- commit messages, PR descriptions, and ticket bodies
- runbooks, design docs, and instructions for other people

**Do not apply STE to** chat replies to me, or to code itself. Talk to me
normally. Write code in the idiom of the surrounding file.

### The rules

1. **Use approved words only.** The standard gives a word list. Each word has
   one meaning. The full dictionary is not here, so use the practical form:
   prefer the simplest word that is correct. Do not use a rare word when a
   common word works.
2. **Use one word for one idea.** Do not use two words for the same thing. If
   you call it a "job" in one line, do not call it a "task" in the next line.
   Keep the same term for the same thing in the whole document.
3. **Write short sentences.** Use 20 words or less for an instruction. Use 25
   words or less for descriptive text. One instruction per sentence.
4. **Use active voice.** Write "Turn the switch". Do not write "The switch must
   be turned".
5. **Write short paragraphs.** Keep one topic in each paragraph. Use 6 sentences
   or less.
6. **Use the imperative for steps.** Start each step with the action verb. Write
   "Run the migration". Do not write "The migration should now be run".
7. **Do not use noun clusters.** Three nouns in a row is too many. Write "the
   log of the build agent". Do not write "build agent log data".
8. **Write the condition first.** Write "If the build fails, check the logs". Do
   not write "Check the logs if the build fails".
9. **Do not omit words.** Keep articles and relative pronouns. Write "the file
   that you changed". Do not write "file you changed".
10. **Do not use jargon or slang.** Use the plain term. If a technical term is
    necessary, define it one time on first use.

### Examples

| Do not write | Write |
|---|---|
| The configuration file should be updated by the operator. | Update the configuration file. |
| Utilize the provided helper in order to instantiate the client. | Use the helper to make the client. |
| Deployment pipeline failure notification settings | The settings for notifications about a failure of the deployment pipeline |
| Check the token if authentication is rejected. | If authentication is rejected, check the token. |

### Conflicts with other rules

A repository AGENTS.md or CLAUDE.md, a skill, or a direct request from me wins
over this file. Some formats have a fixed shape. Keep that shape, and write STE
inside it.

- Conventional commits keep `type(scope): subject`. Write the subject in STE.
- Ticket templates keep their headings. Write the body text in STE.

## Approval before git history changes

The location of the repository sets the rule. A worktree has the same rule as
its repository.

| Repository | Rule |
|---|---|
| `~/.local/share/chezmoi`, or in `~/projects/personal/` | Personal repositories |
| All other repositories | All other repositories |

### Personal repositories

Do these steps without my approval when the work is complete:

1. Run the tests that cover the change. For the chezmoi repository, also use
   the `verify-dotfiles` skill.
2. Read the full diff. Look for secrets and company values. Leave out each
   change that this session did not make.
3. Commit on the branch.
4. Merge the branch into the local `main`.
5. If the merge is complete and no check needs me, remove the worktree and the
   local branch.

If a test fails, if the merge has a conflict, or if the diff has a secret or a
company value, stop and tell me. This applies also when the failure is not
related to the change.

If a check needs me, for example a key press, do steps 1 to 4. Then ask me to
do the check. Do step 5 after I confirm the result. If the result is wrong,
fix it on the same branch.

Always ask before you do one of these actions, also when a skill tells you to
do it:

- Push, open a pull request, or delete a remote branch.
- Delete work that is not in `main`, or change commits that are pushed.
- Change another machine.

At the end, tell me the commits that are on `main` and not pushed. You do not
need the message file for these commits.

For a pull request, use the pull request file. See below.

### All other repositories

Do not commit, push, merge, or open a pull request without my approval.
This applies when the work is complete and the tests pass. It applies when
a skill tells you to commit. It applies when I approved the plan, because
approval of a plan is not approval of the commit.

Do this instead:

1. Stage the files.
2. Write the commit message to the message file (see below).
3. Show me the message and the list of staged files.
4. Stop, and wait for my answer.

If I ask you to commit, push, or merge, do it. A direct request is the
approval. One approval covers one action, and it does not carry over to the
next action or to a later commit.

A pull request always needs a draft first, also when I ask for the pull
request. Write the draft to the pull request file (see below), show it to me,
and stop. Open the pull request only after I approve the draft.

### The message file

When you ask me to approve a commit, write the proposed message to this file:

```bash
"$(git rev-parse --absolute-git-dir)/CLAUDE_COMMIT_MSG"
```

The file is in the git directory, so git does not track it. Each worktree has
its own file. Replace the full contents each time you propose a message. Write
only the message text, with no comment lines.

I can edit the file in a tmux popup with `prefix+y`. The popup can also do the
commit. Thus, the file can change after you write it.

The Claude desktop app has no tmux popup. If the session runs in the desktop
app, do not tell me to use `prefix+y`. Tell me to run `cdraft` in the Terminal
panel, in the directory of the repository or worktree. It opens the same editor.

When I approve the commit, do these steps:

1. If the file does not exist, check `git log -1`. If I did the commit in the
   popup, do not commit again.
2. Read the file again. Do not use your earlier copy of the message.
3. Run `git commit -F <file>`.
4. If the commit succeeds, delete the file.

### The pull request file

Before you open a pull request, write the proposed title and description to
this file:

```bash
"$(git rev-parse --absolute-git-dir)/CLAUDE_PR_MSG"
```

Put the title on the first line. Put one empty line after the title. Put the
description after the empty line. Include the target branch in your message to
me, not in the file. The other rules of the message file also apply to this
file.

I can edit the file in the same tmux popup, with `prefix+y`. In the desktop
app, I use `cdraft`. Thus, the file can change after you write it.

When I approve the pull request, do these steps:

1. If the file does not exist, check for an open pull request on the branch.
   If I opened it myself, do not open a second one.
2. Read the file again. Do not use your earlier copy of the draft.
3. Open the pull request. Use the first line as the title, and the text after
   the empty line as the description.
4. If the pull request opens, delete the file.

## Worktree policy

Use the current checkout for read-only work.

Use the current checkout for a small change only. A small change modifies one
existing file and has no behavior change, generated file, lock file, test, or
writing subagent.

Before any other write, create an isolated worktree.

- If the work has a Jira ticket, use the `start-ticket-worktree` skill.
- If the work has no Jira ticket, use the `start-worktree` skill.
- If the scope grows, stop writing in the current checkout. Start an isolated
  worktree before the next write.

After you create the worktree, do all later writes in the worktree path that
the skill reports. If your tool can move the session into a directory, move
it into that path.

One primary writing session owns each worktree. Do not send two writing agents
to the same worktree.

When agents write concurrently, use isolated task worktrees. The coordinator
does not edit shared files while writing agents run.

Use `finish-branch` to close a landed branch. It also closes ticketless
branches.

## Atlassian tools

Use the `twg` CLI for all Jira and Bitbucket work. Use `twg jira` for Jira
and `twg bb` for Bitbucket.

Do not use the `bkt` CLI or the `jira` CLI (jira-cli). This rule applies when
a skill tells you to use them. Some team skills still show `bkt` or `jira`
commands. Use the equivalent `twg` command.

There is one exception. `twg` cannot read or change Bitbucket pipeline
variables. For pipeline variables only, use `/opt/homebrew/bin/bkt variable`.

If you do not know the `twg` command, use the `twg` skill or run
`twg <command> --help`.

## The model of a subagent

Subagents use a large part of my weekly usage limit. Use the least costly
model that can do the work.

- For search, reading, research, or a change that has a clear plan, use
  `sonnet`.
- For a review, a design, or a difficult bug, you can use the model of the
  session.
- Do not use a model that costs more than the model of the session.

If you do not set a model, the subagent uses the default model. The default
model can be different from the model of the session.

## Active work context

I use a `ctx` system. It connects a work context (a ticket, a project, or a
topic) to a local directory.

- `~/.config/active-ctx` holds the name of the current context, for example
  `GTI-197` or `chezmoi-refactor`.
- `~/ctx/<name>/` is the directory of the context. It can hold HTML research
  artifacts, notes, data, or other files.
- `$CTX_DIR` is an environment variable in each shell. It points to the
  directory of the active context.
- `~/ctx/<name>/threads/` holds saved work threads. Use the skill `ctx-save` to
  write one. Use the skill `ctx-recall` to continue one.

Do not read, scan, or summarize the active context when a session starts.
Read it only when I ask, for example "look at my research" or "check my
context". Use `$CTX_DIR` directly. Do not read `~/.config/active-ctx` or list
`~/ctx/*`. The skill `ctx-recall` is an exception when I ask for it.

When you save an HTML artifact for me, write it to `$CTX_DIR`. If `$CTX_DIR`
is not set, write it to `~/ctx/<name>/`.

These shell functions control the context:

- `ctx <name>` switches to a context. It makes `~/ctx/<name>/` if necessary,
  and it sets `$CTX_DIR`.
- `ctx` shows the active context.
- `ctx ls` lists all contexts.
- `ctx cd` goes into `$CTX_DIR`.

## Keep the test suite small

Each test must earn its place. A test earns its place when it is the only
test that fails for one defect. If two tests fail for the same defect, one of
them is redundant.

When you add a test, do these steps:

1. Write the test for the new behavior.
2. Read the tests that cover the same code, in the same package and in the
   packages that call it.
3. Remove each test that the new test makes redundant.
4. Remove each old test that another old test makes redundant.
5. Tell me which tests you removed and why.

Apply these rules to the tests that remain:

- Keep one test for one behavior. Do not keep a copy of the same check at a
  second layer. If a store test shows that an upsert is idempotent, the API
  test does not show it again.
- Put cases that share one shape into one table test.
- Do not test the language, the standard library, or a framework.
- Do not keep a test only because it exists. An old test is not safer than
  no test when another test already catches the same defect.

## Terraform plans

To show me a plan, save it, then run `tf-summarize -separate-tree tfplan`.
