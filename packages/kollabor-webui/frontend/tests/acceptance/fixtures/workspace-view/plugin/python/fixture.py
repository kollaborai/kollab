from fastapi import APIRouter

def make_router(ctx):
    router=APIRouter()
    @router.get("/workspace")
    def workspace():
        scope=ctx.workspace_sessions.resolve()
        return {"marker":(scope.workspace_root/"marker.txt").read_text(),"session":scope.session_id}
    return router
