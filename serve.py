"""تشغيل الإنتاج بإعدادات سريعة:  python serve.py
(ATLOB_THREADS لعدد الخيوط، الافتراضي 16؛ HOST/PORT للعنوان والمنفذ.)
خلي worker واحد (process واحد) لأن حدود المحاولات والكاش في الذاكرة؛ الخيوط هي اللي بتخدم الطلبات بالتوازي."""
import os

from waitress import serve

from atlob import create_app

if __name__ == "__main__":
    serve(
        create_app(),
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        threads=int(os.environ.get("ATLOB_THREADS", "16")),   # الافتراضي في waitress 4 بس: أي polling كتير كان بيعمل طابور
        connection_limit=int(os.environ.get("ATLOB_CONNECTIONS", "500")),
        channel_timeout=60,
        cleanup_interval=20,
        max_request_body_size=7 * 1024 * 1024,
        ident="atlob",
    )
