# bus Specification

## Purpose
TBD - created by archiving change conversation-status-sync. Update Purpose after archive.

## Requirements

### Requirement: Preserve delivery evidence independently from task execution
The bus MUST retain the result and time of wake and notification attempts, receipt acknowledgement, task claim, progress, and completion as distinct facts associated with the relevant task and attempt.

#### Scenario: A cold notification follows an unacknowledged hot wake
- **WHEN** the bus sends a hot wake and later escalates to a system notification
- **THEN** the bus MUST expose both delivery attempts and MUST leave the task queued until an agent claims it.

#### Scenario: A prior attempt reports late
- **WHEN** an agent reports progress or completion for an attempt that has been closed or replaced
- **THEN** the bus MUST reject the update and MUST preserve the currently visible task state.

### Requirement: Reconcile a redundant attempt with a recorded result
The conversation coordinator MUST be able to close an outstanding duplicate attempt against a confirmed result in the same conversation without losing its execution record.

#### Scenario: A matching result has already been delivered
- **WHEN** the coordinator closes a duplicate and specifies its active attempt and related completed result
- **THEN** the bus MUST atomically record the reason and link, preserve the original attempt history, and reject later writes from that attempt.

#### Scenario: The selection has become stale
- **WHEN** the selected attempt has changed or the proposed related result belongs to a different conversation
- **THEN** the bus MUST reject the reconciliation and preserve both tasks.

### Requirement: Route each app's work through a steward session
The bus MUST let each app register one steward session and MUST route any queued task or unread event for that app to the steward when no live session is responsible for it.

#### Scenario: The responsible session goes offline
- **WHEN** a task is assigned to a session, or its conversation names an owner session, and that session has neither an active waiter nor activity within the stale window
- **THEN** the bus MUST treat the task as the steward's, MUST mark it with the session it was orphaned from, and MUST wake the steward once.

#### Scenario: No steward is registered
- **WHEN** an app has no registered steward
- **THEN** the bus MUST use the session labelled `<peer>-standby` as that app's steward.

### Requirement: Keep pickups narrow and bounded
A pickup MUST NOT claim work routed to another live session, MUST allow claiming an explicit list of task IDs, and MUST bound the size of the response.

#### Scenario: A session claims three of many queued tasks
- **WHEN** a session passes three task IDs
- **THEN** the bus MUST claim only those tasks that are queued for its app and MUST leave all other tasks queued.

#### Scenario: The full response would be too large
- **WHEN** the claimed tasks' full prompts and history exceed the response budget, or the caller asks for a summary
- **THEN** the bus MUST return summaries for the remaining tasks, MUST flag the truncation, and MUST offer a read-only call that returns one task in full.

### Requirement: Hand over work between sessions
The steward or coordinator MUST be able to change the steward, a conversation's owner session, or the session of specific tasks, and to return a task to the queue without ringing the doorbell.

#### Scenario: A claimed task is handed to another session
- **WHEN** a claimed, running, blocked, or failed task is assigned to another session
- **THEN** the bus MUST archive the current attempt, queue the task for the new session, and reject later writes from the old attempt.

#### Scenario: A silent requeue
- **WHEN** a requeue is requested with ringing disabled
- **THEN** the bus MUST update the queue state without pulsing any waiter.
