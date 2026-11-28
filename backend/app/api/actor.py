"""Who made a request: the editor (default) or the agent's MCP server (`X-Actor: agent`).

Single local user (CLAUDE.md §12): this labels versions for the history and the log, it is not
an access control.
"""

from typing import Annotated, Literal

from fastapi import Depends, Header

RequestActor = Literal["user", "agent"]


def request_actor(
    x_actor: Annotated[RequestActor, Header(description="`agent` from the agent's MCP server")] = (
        "user"
    ),
) -> RequestActor:
    return x_actor


Actor = Annotated[RequestActor, Depends(request_actor)]
