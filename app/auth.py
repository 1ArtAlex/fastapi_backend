from dataclasses import dataclass

from fastapi import Header, HTTPException, status


KNOWN_ACTIONS = {
    "approval:read",
    "approval:create",
    "approval:decide",
    "approval:cancel",
}


@dataclass(frozen=True)
class Principal:
    workspace_id: str
    user_id: str
    actions: frozenset[str]

    def require_workspace(self, workspace_id: str) -> None:
        if self.workspace_id != workspace_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Authenticated workspace does not match the requested workspace",
            )

    def require_action(self, action: str) -> None:
        if action not in self.actions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required action: {action}",
            )


def get_principal(
    x_workspace_id: str = Header(min_length=1, max_length=128),
    x_user_id: str = Header(min_length=1, max_length=128),
    x_actions: str = Header(min_length=1),
) -> Principal:
    actions = frozenset(
        action.strip() for action in x_actions.split(",") if action.strip()
    )
    unknown = actions - KNOWN_ACTIONS
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-Actions contains an unsupported action",
        )
    return Principal(
        workspace_id=x_workspace_id.strip(),
        user_id=x_user_id.strip(),
        actions=actions,
    )