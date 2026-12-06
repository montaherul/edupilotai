@echo off
REM Start the FastAPI backend and the Streamlit UI in two separate windows.
cd /d "%~dp0"
start "EduPilot API" cmd /k "python -m uvicorn backend.main:app --reload --port 8000"
start "EduPilot UI" cmd /k "python -m streamlit run app.py"
echo EduPilot AI is starting: API on http://localhost:8000, UI on http://localhost:8501
