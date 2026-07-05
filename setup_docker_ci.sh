#!/bin/bash
# ============================================================
# setup_docker_ci.sh
# Run this from the ROOT of your project (ai-support-agent, or any repo).
# It scaffolds: requirements.txt, a basic test, a Dockerfile,
# .dockerignore, and a GitHub Actions CI/CD workflow.
#
# Usage:
#   chmod +x setup_docker_ci.sh
#   ./setup_docker_ci.sh
# ============================================================

set -e  # stop the script immediately if any command fails

echo "Setting up CI/CD + Docker scaffolding in: $(pwd)"

# ---- 1. requirements.txt ----
if [ ! -f "requirements.txt" ]; then
  echo "-> No requirements.txt found, generating one from your environment..."
  pip freeze > requirements.txt
else
  echo "-> requirements.txt already exists, skipping."
fi

# ---- 2. Minimal test file (only if you have none) ----
if [ ! -f "test_basic.py" ]; then
  echo "-> Creating test_basic.py (edit the import to match your real entry file)"
  cat > test_basic.py << 'EOF'
def test_app_imports():
    import app  # change "app" to your actual main file name if different
    assert app is not None
EOF
fi

# ---- 3. Dockerfile ----
if [ ! -f "Dockerfile" ]; then
  echo "-> Creating Dockerfile (edit app.py / port 5000 if yours differ)"
  cat > Dockerfile << 'EOF'
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 5000
CMD ["python", "app.py"]
EOF
fi

# ---- 4. .dockerignore ----
if [ ! -f ".dockerignore" ]; then
  echo "-> Creating .dockerignore"
  cat > .dockerignore << 'EOF'
__pycache__/
*.pyc
.git
.env
venv/
EOF
fi

# ---- 5. GitHub Actions workflow ----
mkdir -p .github/workflows
if [ ! -f ".github/workflows/ci.yml" ]; then
  echo "-> Creating .github/workflows/ci.yml"
  cat > .github/workflows/ci.yml << 'EOF'
name: CI

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - name: Check out code
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install dependencies
        run: pip install -r requirements.txt

      - name: Run tests
        run: pytest

      - name: Build Docker image
        run: docker build -t ai-support-agent .
EOF
fi

echo ""
echo "Done. Files created/checked:"
echo "  - requirements.txt"
echo "  - test_basic.py"
echo "  - Dockerfile"
echo "  - .dockerignore"
echo "  - .github/workflows/ci.yml"
echo ""
echo "Next steps (do these yourself, on purpose, don't skip):"
echo "  1. Open Dockerfile and test_basic.py, fix 'app.py' / port 5000 if your entry file differs."
echo "  2. Build locally:   docker build -t ai-support-agent ."
echo "  3. Run it:          docker run -p 5000:5000 ai-support-agent"
echo "  4. Commit and push: git add . && git commit -m 'Add Docker + CI/CD pipeline' && git push"
echo "  5. Check the Actions tab on GitHub to see the pipeline run."
