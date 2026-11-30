"""
Database Connection Test Script for SQMS
Verifies:
1. Pydantic settings loading from backend/.env.
2. SQLAlchemy async engine and asyncpg driver initialization.
3. Connection to the sqms_db PostgreSQL database.
4. Proper session lifecycle via get_db().
"""
import asyncio
from sqlalchemy import text
from app.core.config import settings
from app.database import engine, get_db


async def test_connection():
    # Mask password for display
    url = settings.DATABASE_URL
    if "@" in url:
        prefix, host_part = url.split("@", 1)
        scheme_user = prefix.split(":")[0] + "://" + prefix.split("//")[-1].split(":")[0]
        masked_url = f"{scheme_user}:****@{host_part}"
    else:
        masked_url = url

    print(f"Configured DATABASE_URL: {masked_url}")
    print(f"Project: {settings.PROJECT_NAME}")
    print(f"Environment: {settings.ENVIRONMENT}")
    print("\nAttempting connection to PostgreSQL via asyncpg...")

    try:
        async for session in get_db():
            result = await session.execute(text("SELECT current_database(), current_user, version();"))
            db_name, user, version = result.fetchone()
            print("\n[SUCCESS] Database connection verified successfully!")
            print(f" - Current Database: {db_name}")
            print(f" - Current User: {user}")
            print(f" - PostgreSQL Version: {version}")
            break
    except Exception as e:
        print(f"\n[FAILED] Connection test failed: {type(e).__name__}: {e}")
        print("\nTroubleshooting tips:")
        print("1. Verify that your PostgreSQL service is running.")
        print("2. Verify that the database 'sqms_db' exists.")
        print("3. Open backend/.env and replace 'YOUR_PASSWORD' in DATABASE_URL with your actual PostgreSQL password.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(test_connection())

