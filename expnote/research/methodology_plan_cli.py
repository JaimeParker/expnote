"""CLI registration for methodology plan commands and review repair."""

import typer

from expnote.research.commands import JsonOption, ProjectOption
from expnote.research.envelope import CommandResult
from expnote.research.methodology_plan import (
    apply_plan_review_sync,
    confirmed_results,
    preview_review_sync,
    record_plan,
)
from expnote.research.view import open_view


def register(app):
    from expnote.research.methodology_cli import (
        AgentOption,
        ApplyOption,
        ManyOption,
        _many,
        _user_cmd,
        _write_cmd,
    )

    plan_app = typer.Typer(help="Record why a plan is being run before approval.")
    app.add_typer(plan_app, name="plan")

    @plan_app.command("link")
    def link(
        plan: str = typer.Argument(..., help="The plan ID."),
        tests: ManyOption = typer.Option(  # noqa: B008
            None,
            "--tests",
            help="Required: a live Decision or Question the plan tests "
            "(repeat for several).",
        ),
        prediction: str = typer.Option(..., help="The agent's testable prediction."),
        project: ProjectOption = None,
        as_json: JsonOption = False,
        apply: ApplyOption = False,
        agent: AgentOption = None,
    ):
        """Link a plan to methodology with a prediction."""

        def action(store, context, by):
            with open_view(context=context) as view:
                return record_plan(
                    store, view, plan, tests=_many(tests), prediction=prediction, by=by
                )

        _write_cmd("plan link", as_json, project, apply, agent, action)

    @plan_app.command("request")
    def request(
        plan: str = typer.Argument(..., help="The plan ID."),
        quote: str | None = typer.Option(None, help="The user's verbatim request."),
        choice: str | None = typer.Option(
            None, help="The user's terminal choice JSON."
        ),
        tests: ManyOption = typer.Option(  # noqa: B008
            None, "--tests", help="A live Decision or Question the plan tests (repeat)."
        ),
        prediction: str = typer.Option("", help="The agent's optional prediction."),
        project: ProjectOption = None,
        as_json: JsonOption = False,
        apply: ApplyOption = False,
        agent: AgentOption = None,
    ):
        """Record the user's request for a plan, optionally linking what it tests."""

        def action(store, context, by):
            with open_view(context=context) as view:
                return record_plan(
                    store,
                    view,
                    plan,
                    tests=_many(tests),
                    prediction=prediction,
                    by=by,
                    requested=True,
                )

        _user_cmd(
            "plan request",
            as_json,
            project,
            apply,
            agent,
            (quote, choice, None),
            action,
            what="requests a plan",
        )



def review_sync(project, as_json, apply, agent):
    from expnote.research.discuss_cli import invoked, run_command
    from expnote.research.methodology_cli import _agent

    command = invoked("discuss review --sync")

    def run():
        actor = _agent(agent) if agent is not None else "system"
        with open_view(project) as view:
            results = confirmed_results(view.snapshot)
            if apply:
                items, warnings = apply_plan_review_sync(
                    view, results, command, actor=actor
                )
                return CommandResult({"items": items, "applied": bool(items)}, warnings)
            items = preview_review_sync(view.project_id, results)
            return CommandResult({"items": items, "applied": False}, exit_code=4)

    def render(data):
        return "\n".join(
            f"{item['id']}: {item['reason']}"
            + (" Move Decision to review." if item["moveToReview"] else "")
            for item in data["items"]
        ) or "No review marks to repair."

    run_command(command, as_json, run, render)
