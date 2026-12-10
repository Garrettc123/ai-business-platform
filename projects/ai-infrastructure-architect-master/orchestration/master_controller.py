"""Master Controller - Orchestrates all agent swarms and coordinates infrastructure management."""

import json
import time
import threading
from datetime import datetime
from typing import Dict, List, Optional
from enum import Enum

class AgentType(Enum):
    """Types of agents in the system."""
    DOCUMENTATION = "documentation"
    MAPPING = "mapping"
    QUERY = "query"
    MONITOR = "monitor"
    DIAGNOSTIC = "diagnostic"
    REMEDIATION = "remediation"
    DEPENDENCY = "dependency"
    SECURITY = "security"
    PERFORMANCE = "performance"

class SwarmType(Enum):
    """Types of agent swarms."""
    EXPLAIN = "explain"
    REPAIR = "repair"
    UPGRADE = "upgrade"

class MasterController:
    """Central orchestrator for all infrastructure agents."""
    
    def __init__(self, config: Dict):
        self.config = config
        self.agents = {}
        self.swarms = {}
        self.task_queue = []
        self.results = []
        self.system_state = {
            'status': 'initializing',
            'health': 100,
            'agents_active': 0,
            'tasks_completed': 0
        }
        
    def initialize(self):
        """Initialize all agent swarms."""
        print("Initializing AI Infrastructure Architect Master...")
        
        # Initialize Explain Swarm
        self.swarms[SwarmType.EXPLAIN] = {
            'agents': [],
            'status': 'active',
            'tasks': []
        }
        
        # Initialize Repair Swarm
        self.swarms[SwarmType.REPAIR] = {
            'agents': [],
            'status': 'active',
            'tasks': []
        }
        
        # Initialize Upgrade Swarm
        self.swarms[SwarmType.UPGRADE] = {
            'agents': [],
            'status': 'active',
            'tasks': []
        }
        
        self.system_state['status'] = 'running'
        print("Initialization complete. All swarms operational.")
    
    def register_agent(self, agent_type: AgentType, swarm_type: SwarmType, agent_instance):
        """Register an agent with the controller."""
        agent_id = f"{swarm_type.value}_{agent_type.value}_{len(self.agents)}"
        
        self.agents[agent_id] = {
            'id': agent_id,
            'type': agent_type,
            'swarm': swarm_type,
            'instance': agent_instance,
            'status': 'active',
            'tasks_completed': 0,
            'registered_at': datetime.now().isoformat()
        }
        
        self.swarms[swarm_type]['agents'].append(agent_id)
        self.system_state['agents_active'] += 1
        
        print(f"Agent registered: {agent_id}")
        return agent_id
    
    def dispatch_task(self, task: Dict) -> str:
        """Dispatch a task to the appropriate swarm."""
        task_id = f"task_{len(self.task_queue)}_{int(time.time())}"
        task['id'] = task_id
        task['status'] = 'queued'
        task['created_at'] = datetime.now().isoformat()
        
        # Determine which swarm should handle the task
        swarm_type = self._determine_swarm(task)
        task['assigned_swarm'] = swarm_type.value
        
        self.task_queue.append(task)
        self.swarms[swarm_type]['tasks'].append(task_id)
        
        print(f"Task dispatched: {task_id} -> {swarm_type.value} swarm")
        return task_id
    
    def _determine_swarm(self, task: Dict) -> SwarmType:
        """Determine which swarm should handle a task."""
        task_type = task.get('type', '').lower()
        
        if any(keyword in task_type for keyword in ['document', 'explain', 'map', 'query']):
            return SwarmType.EXPLAIN
        elif any(keyword in task_type for keyword in ['monitor', 'repair', 'fix', 'heal']):
            return SwarmType.REPAIR
        elif any(keyword in task_type for keyword in ['update', 'upgrade', 'patch', 'optimize']):
            return SwarmType.UPGRADE
        
        # Default to explain swarm
        return SwarmType.EXPLAIN
    
    def process_tasks(self):
        """Process queued tasks by distributing to agents."""
        while self.task_queue:
            task = self.task_queue.pop(0)
            
            if task['status'] != 'queued':
                continue
            
            swarm_type = SwarmType(task['assigned_swarm'])
            agents = self.swarms[swarm_type]['agents']
            
            if agents:
                # Select best available agent
                agent_id = self._select_agent(agents)
                
                # Assign task to agent
                task['status'] = 'processing'
                task['assigned_agent'] = agent_id
                task['started_at'] = datetime.now().isoformat()
                
                print(f"Task {task['id']} assigned to {agent_id}")
                
                # Execute task (in real implementation, this would be async)
                result = self._execute_task(task, agent_id)
                
                # Record result
                task['status'] = 'completed'
                task['completed_at'] = datetime.now().isoformat()
                task['result'] = result
                
                self.results.append(task)
                self.system_state['tasks_completed'] += 1
                self.agents[agent_id]['tasks_completed'] += 1
    
    def _select_agent(self, agent_ids: List[str]) -> str:
        """Select the best agent for a task based on load balancing."""
        # Simple round-robin selection
        # In production, this would consider agent load, specialization, etc.
        if agent_ids:
            return agent_ids[0]
        return None
    
    def _execute_task(self, task: Dict, agent_id: str) -> Dict:
        """Execute a task using the assigned agent."""
        agent = self.agents.get(agent_id)
        if not agent:
            return {'error': 'Agent not found'}
        
        # In real implementation, call the actual agent instance
        # agent['instance'].execute(task)
        
        return {
            'success': True,
            'message': f"Task processed by {agent_id}",
            'timestamp': datetime.now().isoformat()
        }
    
    def monitor_system(self):
        """Monitor overall system health and performance."""
        while True:
            # Calculate system health
            active_agents = sum(1 for a in self.agents.values() if a['status'] == 'active')
            health = (active_agents / max(1, len(self.agents))) * 100
            
            self.system_state['health'] = health
            self.system_state['agents_active'] = active_agents
            
            # Check for issues
            if health < 80:
                print(f"WARNING: System health at {health:.1f}%")
            
            time.sleep(60)  # Check every minute
    
    def get_status(self) -> Dict:
        """Get current system status."""
        return {
            'system': self.system_state,
            'swarms': {
                swarm_type.value: {
                    'status': swarm['status'],
                    'agents': len(swarm['agents']),
                    'tasks': len(swarm['tasks'])
                }
                for swarm_type, swarm in self.swarms.items()
            },
            'agents': len(self.agents),
            'tasks_queued': len(self.task_queue),
            'tasks_completed': self.system_state['tasks_completed']
        }
    
    def start(self):
        """Start the master controller."""
        self.initialize()
        
        # Start monitoring thread
        monitor_thread = threading.Thread(target=self.monitor_system, daemon=True)
        monitor_thread.start()
        
        print("Master Controller started successfully")
        print(json.dumps(self.get_status(), indent=2))

if __name__ == "__main__":
    config = {}
    controller = MasterController(config)
    controller.start()
    
    # Example task dispatch
    controller.dispatch_task({
        'type': 'document_infrastructure',
        'description': 'Generate documentation for all systems'
    })