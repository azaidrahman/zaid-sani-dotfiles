---
name: slack-reminder
description: Use when the user asks for a Slack reminder about leftovers, follow-ups or open items, for example "set a reminder on slack to check the leftovers at 9am", "remind me on slack tomorrow about this", "put the open items in a slack reminder". Writes one numbered line for each item in the format "Name - DO WHAT - PIC - DUE", schedules it as a Slack message to the user at the time that they gave, and adds one Slack to-do for each line.
---

# Slack reminder

The user wants a short list that they can read at a glance. Each reminder
has two parts:

- A scheduled Slack message to the user, with the full list. Slackbot sends
  it at the reminder time, so the user gets a notification.
- One Slack to-do for each line, so the user can tick off each item.

Do both every time. Do not put all the items in one long line or in one
to-do title.

## The format

Write one line for each item. Use this format and no other text in the line:

```text
N. <Name> - <DO WHAT> - <PIC> - <DUE>
```

| Field | What to write |
|---|---|
| `N.` | The item number, from 1. |
| `<Name>` | A short label for the item, 2 to 5 words. Example: `demo DNS move`. |
| `<DO WHAT>` | The action, in the imperative. Start with the verb. Keep it to one clause. Example: `Move demo.trudax.ai DNS to the non-prd LB`. |
| `<PIC>` | The person in charge: the name of one person or one team. Use the name of the user for their own items. If you do not know the person, write `TBD`. Do not guess a name. |
| `<DUE>` | A date and a time (`16 Dec 9:00am`), or the event that starts the item (`after stg testing ends`). If you do not know it, write `TBD`. |

Put one header line before the list: `Reminder: <topic>`. Do not add other
text, reasons, or links after the list.

Example:

```text
Reminder: Trudax GTI-1044 leftovers
1. PR #872 - Review and merge the non-prd LB PR - Zaid - 16 Dec 9:00am
2. demo DNS move - Move demo.trudax.ai DNS to the non-prd LB - Zaid - after stg testing ends
3. whatsapp /dispatch - Add auth to /dispatch and /metrics - Trudax team - TBD
```

## Steps

1. Collect the open items from the conversation. Put each item on one line.
   If one item has two owners, split it into two lines.
2. Get the reminder time from the user. Convert it to a Unix timestamp in
   the local time zone: `date -j -f '%Y-%m-%d %H:%M:%S' '<date> <time>:00' '+%s'`.
   The time must be at least 2 minutes in the future.
3. Get the Slack user ID of the user. The `slack_search_users` tool gives it
   in its description ("Current logged in user's Slack user_id").
4. Schedule the message with `slack_schedule_message`. Use the user ID as
   `channel_id`, so that Slackbot sends the message to the user at that time.
5. Add one to-do for each line with `slack_create_todo`:
   - `title`: the line, with its number. Example:
     `1. PR #872 - Review and merge the non-prd LB PR - Zaid - 16 Dec 9:00am`.
   - `date_due`: the reminder time, as a local datetime
     (`2026-12-16 09:00:00`). Use the reminder time also for a line that
     has an event or `TBD` as its due. The real due stays in the title.
   Send the calls in parallel. Read back the `Due` value of each result.
6. Show the list and the time to the user. Tell them that they can change or
   delete a scheduled message only in Slack, at "Drafts and sent". The API
   cannot change it or delete it. To-dos can change with `slack_update_todo`.

If the user cleared an old reminder and asks for it again, do steps 4 and 5
again. If the old to-dos are still open, mark them `completed` with
`slack_update_todo` first, so that each item has only one to-do.

A message to the user is not a message to another person, so you do not need
a draft first. If the user wants the reminder in a channel or for another
person, make a draft (`slack_send_message_draft`) and wait for their go.

## Do not

- Do not put the full list in one to-do. A to-do title is one line, so the
  items run together. Make one to-do for each line.
- Do not invent a PIC or a due time to fill a field. Write `TBD`.
- Do not write the reasons for an item. The line must fit on one row.
