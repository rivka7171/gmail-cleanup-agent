# Builds agent.exe (React UI + FastAPI + LangGraph + Gmail MCP server in one console exe)
# Usage:  powershell -ExecutionPolicy Bypass -File build_exe.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "==> Building the React frontend"
Push-Location frontend
npm install --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw "npm install failed" }
npm run build            # emits into ../agent/static
if ($LASTEXITCODE -ne 0) { throw "frontend build failed" }
Pop-Location

Write-Host "==> Building agent.exe with PyInstaller"
$py = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
& $py -m PyInstaller --noconfirm --clean --onefile --console --name agent `
    --paths . `
    --add-data "agent/static;agent/static" `
    --collect-all langgraph --collect-all langgraph_checkpoint --collect-all langchain_core `
    --collect-all langsmith `
    --collect-submodules mcp.server --collect-submodules mcp.client --collect-submodules mcp.shared `
    --collect-all googleapiclient --collect-all google_auth_oauthlib `
    --hidden-import agent.mcp_gmail_server --hidden-import agent.mock_mailbox `
    --hidden-import uvicorn.logging --hidden-import uvicorn.loops.auto --hidden-import uvicorn.protocols.http.auto `
    --hidden-import uvicorn.protocols.websockets.auto --hidden-import uvicorn.lifespan.on `
    agent/cli.py

Write-Host "==> Done: dist\agent.exe"
