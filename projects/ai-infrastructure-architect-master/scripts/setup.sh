#!/bin/bash
# Setup script for AI Infrastructure Architect Master

set -e

echo "===================================="
echo "AI Infrastructure Architect Master"
echo "Setup Script"
echo "===================================="
echo ""

# Check prerequisites
echo "Checking prerequisites..."

command -v python3 >/dev/null 2>&1 || { echo "Python 3 is required but not installed. Aborting." >&2; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "Docker is required but not installed. Aborting." >&2; exit 1; }
command -v kubectl >/dev/null 2>&1 || { echo "kubectl is required but not installed. Aborting." >&2; exit 1; }

echo "✓ All prerequisites met"
echo ""

# Create virtual environment
echo "Creating Python virtual environment..."
python3 -m venv venv
source venv/bin/activate

echo "✓ Virtual environment created"
echo ""

# Install Python dependencies
echo "Installing Python dependencies..."
cat > requirements.txt << EOF
langchain>=0.1.0
autogen>=0.2.0
crewai>=0.1.0
prometheus-client>=0.19.0
kubernetes>=28.0.0
psycopg2-binary>=2.9.0
redis>=5.0.0
pyyaml>=6.0.0
requests>=2.31.0
click>=8.1.0
EOF

pip install -r requirements.txt

echo "✓ Dependencies installed"
echo ""

# Create directory structure
echo "Creating directory structure..."
mkdir -p agents/explain agents/repair agents/upgrade
mkdir -p orchestration monitoring infrastructure knowledge-base
mkdir -p config scripts logs data

echo "✓ Directory structure created"
echo ""

# Initialize configuration
echo "Initializing configuration..."
cp config/system_config.yaml config/system_config.local.yaml

echo "✓ Configuration initialized"
echo ""

# Setup monitoring
echo "Setting up monitoring stack..."
docker-compose -f monitoring/docker-compose.yml up -d

echo "✓ Monitoring stack started"
echo ""

echo "===================================="
echo "Setup complete!"
echo "===================================="
echo ""
echo "Next steps:"
echo "1. Configure your environment: vim config/system_config.local.yaml"
echo "2. Initialize the brain: ./scripts/init-brain.sh"
echo "3. Start agent swarms: ./scripts/start-swarms.sh"
echo ""
echo "Monitoring dashboards:"
echo "- Prometheus: http://localhost:9090"
echo "- Grafana: http://localhost:3000"
echo ""