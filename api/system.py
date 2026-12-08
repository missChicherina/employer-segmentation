from pathlib import Path
from fastapi import APIRouter
from fastapi.responses import HTMLResponse, FileResponse
from database import check_database_connection

router = APIRouter()
BASE_DIR = Path(__file__).resolve().parents[1]

@router.get("/dashboard", include_in_schema=False)
def dashboard():
    return FileResponse(
        BASE_DIR / "static" / "index.html"
    )

@router.get("/", response_class=HTMLResponse)
def home():
    return """
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <title>Сегментация работодателей МСП</title>
        <style>
            body {
                font-family: Arial, sans-serif;
                background-color: #f3f5f8;
                margin: 0;
                padding: 60px 20px;
            }

            .container {
                max-width: 850px;
                margin: auto;
                padding: 40px;
                background: white;
                border-radius: 12px;
                box-shadow: 0 4px 20px #00000010;
            }

            h1 {
                color: #234b78;
            }

            p {
                color: #475569;
                line-height: 1.7;
            }

            .status {
                color: #16803c;
                font-weight: bold;
            }
        </style>
    </head>

    <body>
        <div class="container">
            <h1>Система сегментации работодателей МСП</h1>

            <p>
                Интеллектуальная информационная система
                для анализа работодателей малого и среднего бизнеса
                и изучения групп работодателей для аналитических
                и прикладных сценариев работы.
            </p>

            <h3>Версия 0.1</h3>

            <p class="status">
                Сервер работает успешно!
            </p>

            <p>
                Веб-интерфейс доступен по адресу /dashboard.
                Система поддерживает сегментацию и аналитические расчеты.
            </p>
        </div>
    </body>
    </html>
    """

@router.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "version": "0.1.0"
    }

@router.get("/api/db-health")
def database_health_check():
    try:
        return check_database_connection()
    except Exception:
        return {
            "status": "error",
            "message": "Не удалось подключиться к базе данных"
        }

