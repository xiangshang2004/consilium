## ADDED Requirements

### Requirement: Show each app's steward and backlog
The window MUST show, for each app, its steward session, whether it is online, the number of queued tasks, and how long the oldest has waited, and MUST make an unattended backlog prominent.

#### Scenario: Backlog without a live handler
- **WHEN** an app has queued or orphaned tasks and its steward is offline, or the oldest queued task has waited longer than 30 minutes
- **THEN** the app's row MUST be highlighted as needing attention and MUST open a panel to change the steward, hand all orphaned tasks to the steward, or assign them to another listed session.

#### Scenario: A session owns work for an app
- **WHEN** the user opens an app's panel from the dock
- **THEN** the panel MUST list that app's sessions with their online state, the conversations they own and their queued work, with an action to make one the steward.
