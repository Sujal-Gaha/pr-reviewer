import json
from typing import Any

from pr_reviewer.main import create_app


def build_schema() -> dict[str, Any]:
    app = create_app()
    return app.openapi()


def dump() -> None:
    print(json.dumps(build_schema(), indent=2))


if __name__ == "__main__":
    dump()
