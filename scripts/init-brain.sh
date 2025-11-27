#!/bin/bash
# Initialize the AI Infrastructure Brain

set -e

echo "===================================="
echo "Initializing Infrastructure Brain"
echo "===================================="
echo ""

source venv/bin/activate

# Initialize knowledge base
echo "Initializing knowledge base..."
python3 << EOF
import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

# Connect to PostgreSQL
conn = psycopg2.connect(
    host="localhost",
    user="postgres",
    password="postgres"
)
conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)

# Create database
cur = conn.cursor()
cur.execute("SELECT 1 FROM pg_database WHERE datname='infrastructure_kb'")
exists = cur.fetchone()
if not exists:
    cur.execute("CREATE DATABASE infrastructure_kb")
    print("✓ Knowledge base created")
else:
    print("✓ Knowledge base already exists")

cur.close()
conn.close()
EOF

echo ""

# Initialize vector database
echo "Initializing vector database..."
python3 << EOF
import redis

r = redis.Redis(host='localhost', port=6379, db=0)
r.set('infrastructure:initialized', 'true')
print("✓ Vector database initialized")
EOF

echo ""

# Scan initial infrastructure
echo "Scanning infrastructure..."
python3 << EOF
import sys
sys.path.append('agents/explain')
from documentation_agent import DocumentationAgent

config = {'update_interval': 300}
agent = DocumentationAgent(config)
agent.auto_update()
print("✓ Initial scan complete")
EOF

echo ""

echo "===================================="
echo "Brain initialization complete!"
echo "===================================="
echo ""
echo "The infrastructure brain is ready."
echo "Run ./scripts/start-swarms.sh to activate all agent swarms."
echo ""