# Tools

Every capability the agent has is a `Tool` (`agent/tools/base.py`) with a name, a
description, a Pydantic input schema, a permission level and a compact structured
result. Tools call domain **services** — never repositories, never SQL.

Permission is enforced by `Tool.run` *before* the body executes, deterministically
(spec RULE 3). Results are compact on purpose: they are fed back to the model, so
they carry short field names and string money (spec 9, rule 12).

Registering everything: `agent/tools/registry.py::default_registry`.

## Finance

| Tool | Permission | Purpose |
|------|-----------|---------|
| `finance.create_expense` | EXECUTE | Record an expense (amount, category, date) |
| `finance.create_income` | EXECUTE | Record income |
| `finance.create_transfer` | EXECUTE | Move money between accounts (never income) |
| `finance.get_balance` | READ | Balance of one account |
| `finance.get_monthly_summary` | READ | Income, expense, net, per-category totals |
| `finance.get_spending_by_category` | READ | Category totals for a month |
| `finance.list_transactions` | READ | Recent transactions, newest first |
| `finance.detect_spending_anomalies` | READ | Categories above their historical baseline |

Anomaly detection is deterministic: a category is flagged when this month exceeds
`max(min_amount, baseline × threshold)`, where the baseline is the average of the
previous `months` complete months. Categories with no history are ignored —
otherwise every first purchase would look like an anomaly.

## Tasks

| Tool | Permission | Purpose |
|------|-----------|---------|
| `tasks.create_task` | EXECUTE | Create a task (due date, estimate, project, tags, dependencies) |
| `tasks.list_tasks` | READ | List tasks, most important and soonest-due first |
| `tasks.update_task` | EXECUTE | Partial update |
| `tasks.complete_task` | EXECUTE | Mark done (refuses while dependencies are open unless `force`) |
| `tasks.delete_task` | **AUTONOMOUS** | Hard delete — destructive, needs the highest level |
| `tasks.get_overdue_tasks` | READ | Unfinished tasks past their due date |
| `tasks.get_upcoming_tasks` | READ | Unfinished tasks due within N days |

## Projects

| Tool | Permission | Purpose |
|------|-----------|---------|
| `projects.create_project` | EXECUTE | Create a project |
| `projects.list_projects` | READ | List projects, most important first |
| `projects.get_project` | READ | One project with its milestones |
| `projects.update_project` | EXECUTE | Partial update |
| `projects.archive_project` | EXECUTE | Archive (hidden from default listings) |
| `projects.create_milestone` | EXECUTE | Add a milestone (progress recomputed) |
| `projects.update_project_progress` | EXECUTE | Set or derive progress |

## Education

| Tool | Permission | Purpose |
|------|-----------|---------|
| `education.create_course` | EXECUTE | Create a course |
| `education.list_courses` | READ | List courses, optionally by term |
| `education.get_course` | READ | Course + standing + components |
| `education.create_assignment` | EXECUTE | Add a graded assignment |
| `education.create_exam` | EXECUTE | Schedule a graded exam |
| `education.list_assignments` | READ | A course's assignments |
| `education.get_upcoming_academic_deadlines` | READ | Ungraded components due within N days |
| `education.record_grade` | EXECUTE | Record a score |
| `education.calculate_grade_projection` | READ | Average needed on remaining components |

Grade projection solves
`earned + remaining_weight × (required / 100) = target` and reports the cases
explicitly rather than raising: already achieved, impossible (> 100% required), and
no remaining components at all.

`education.record_grade` now has a deterministic planner route (`RECORD_GRADE`).
The difficulty is that titles carry digits — in "catat nilai Tugas 1", the `1` is
part of a title, not a score — so the planner resolves the component *first*,
strips its title and course code from the utterance, and only then reads a number
out of what is left. A score still has to be reachable by a signposted form
("nilai 85", "85/100", "dapat 85") or be the last number remaining. Nothing is
guessed: an unresolvable component returns a clarification naming what is on
record, and the component's *kind* comes from the resolved row, so a mislabelled
utterance cannot file an exam score against an assignment.

## Assets

| Tool | Permission | Purpose |
|------|-----------|---------|
| `assets.add_asset` | EXECUTE | Register an asset |
| `assets.list_assets` | READ | List assets, optionally by category |
| `assets.get_asset` | READ | One asset |
| `assets.update_asset` | EXECUTE | Partial update |
| `assets.delete_asset` | **AUTONOMOUS** | Hard delete |

## Inventory

| Tool | Permission | Purpose |
|------|-----------|---------|
| `inventory.add_inventory` | EXECUTE | Add stock |
| `inventory.remove_inventory` | EXECUTE | Consume stock (refuses to go below zero) |
| `inventory.update_quantity` | EXECUTE | Set an absolute quantity |
| `inventory.list_inventory` | READ | List items |
| `inventory.low_stock_items` | READ | Items at or below `min_quantity` |

`inventory.remove_inventory` consumes stock; it does not delete the item. Item
deletion is not exposed to the agent as a casual tool.

## Writing a tool

```python
class MyArgs(BaseModel):
    thing_id: uuid.UUID

class MyTool(Tool[MyArgs]):
    name = "domain.my_tool"
    description = "One sentence the model can act on."
    input_model = MyArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = DomainService(session, source=source)

    async def _run(self, args: MyArgs) -> dict[str, Any]:
        result = await self._service.do_the_thing(args.thing_id)
        return {"success": True, "id": str(result.id)}
```

Then register it and add a formatter branch (see `docs/agent.md`).

Rules: never return ORM objects, never return `Decimal` (use `str`), never return
more rows than the model needs, and never declare a lower permission level than
the action deserves.
