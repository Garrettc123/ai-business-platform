#!/bin/bash
# Start all agent swarms

set -e

echo "===================================="
echo "Starting Agent Swarms"
echo "===================================="
echo ""

source venv/bin/activate

# Start master controller
echo "Starting Master Controller..."
python3 orchestration/master_controller.py &
CONTROLLER_PID=$!
echo "✓ Controller started (PID: $CONTROLLER_PID)"
echo ""

sleep 2

# Start Explain Swarm
echo "Starting Explain Swarm..."
for i in {1..2}; do
    python3 agents/explain/documentation_agent.py &
    echo "  ✓ Documentation Agent $i started"
done
echo ""

# Start Repair Swarm
echo "Starting Repair Swarm..."
for i in {1..3}; do
    python3 agents/repair/monitor_agent.py &
    echo "  ✓ Monitor Agent $i started"
done
echo ""

# Start Upgrade Swarm
echo "Starting Upgrade Swarm..."
python3 agents/upgrade/dependency_agent.py &
echo "  ✓ Dependency Agent started"
echo ""

# Save PIDs
echo $CONTROLLER_PID > .pids/controller.pid
jobs -p > .pids/agents.pid

echo "===================================="
echo "All Agent Swarms Active!"
echo "===================================="
echo ""
echo "System Status:"
echo "- Master Controller: Running (PID: $CONTROLLER_PID)"
echo "- Explain Swarm: 2 agents active"
echo "- Repair Swarm: 3 agents active"
echo "- Upgrade Swarm: 1 agent active"
echo ""
echo "To stop swarms: ./scripts/stop-swarms.sh"
echo "To view logs: tail -f logs/infrastructure.log"
echo ""

# Keep script running
wait