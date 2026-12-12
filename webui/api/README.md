# SOTD Pipeline Analyzer API

FastAPI backend for the SOTD pipeline analyzer web UI.

## Setup

**Note:** The API uses the main project's virtual environment to access the SOTD pipeline modules.

1. Install dependencies into the main project's `.venv` (API deps are part of the project's runtime deps):
```bash
# From the project root
uv sync
source .venv/bin/activate   # or prefix commands below with `uv run`
```

2. (No separate API install step.)

3. Run the development server:
```bash
# From the webui/api directory
cd webui/api
python main.py
```

The API will be available at `http://localhost:8000`

## API Documentation

Once the server is running, you can view the interactive API documentation at:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

## Testing

Run tests with pytest:
```bash
pytest test_main.py
```

## Endpoints

- `GET /` - Root endpoint
- `GET /api/health` - Health check endpoint

## Development

The API is designed to integrate with the existing SOTD pipeline tools and provide web-based access to the analyzer functionality.

### Important Notes

- **Virtual Environment**: Always use the main project's virtual environment (`.venv` in project root), not a separate one
- **Python Path**: The API needs access to the `sotd` module from the main project
- **Dependencies**: All API dependencies are available in the main project's virtual environment

### Quick Start

```bash
# From project root
source .venv/bin/activate
cd webui/api
python main.py
``` 