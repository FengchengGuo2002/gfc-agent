"""进程入口：uvicorn gfc_agent.main:app 使用本模块。"""

from gfc_agent.api.app import create_app

app = create_app()
