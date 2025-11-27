"""Monitor Agent - Continuously watches system health and detects anomalies."""

import time
import json
from datetime import datetime
from typing import Dict, List, Optional
from dataclasses import dataclass

@dataclass
class Metric:
    """Represents a system metric."""
    name: str
    value: float
    timestamp: str
    threshold: float
    status: str

class MonitorAgent:
    """Agent responsible for monitoring infrastructure health."""
    
    def __init__(self, config: Dict):
        self.config = config
        self.metrics = []
        self.alerts = []
        self.baseline = {}
        
    def collect_metrics(self) -> List[Metric]:
        """Collect current system metrics."""
        metrics = [
            Metric("cpu_usage", 0.0, datetime.now().isoformat(), 80.0, "ok"),
            Metric("memory_usage", 0.0, datetime.now().isoformat(), 85.0, "ok"),
            Metric("disk_usage", 0.0, datetime.now().isoformat(), 90.0, "ok"),
            Metric("network_latency", 0.0, datetime.now().isoformat(), 100.0, "ok"),
        ]
        # Logic to collect actual metrics from infrastructure
        return metrics
    
    def analyze_metrics(self, metrics: List[Metric]) -> List[Dict]:
        """Analyze metrics for anomalies and issues."""
        anomalies = []
        
        for metric in metrics:
            if metric.value > metric.threshold:
                anomalies.append({
                    'type': 'threshold_exceeded',
                    'metric': metric.name,
                    'value': metric.value,
                    'threshold': metric.threshold,
                    'severity': self._calculate_severity(metric),
                    'timestamp': metric.timestamp
                })
            
            # Check for unusual patterns
            if self._is_anomalous_pattern(metric):
                anomalies.append({
                    'type': 'anomalous_pattern',
                    'metric': metric.name,
                    'description': 'Unusual pattern detected',
                    'severity': 'medium',
                    'timestamp': metric.timestamp
                })
        
        return anomalies
    
    def _calculate_severity(self, metric: Metric) -> str:
        """Calculate severity level based on metric value."""
        if metric.value > metric.threshold * 1.5:
            return 'critical'
        elif metric.value > metric.threshold * 1.2:
            return 'high'
        elif metric.value > metric.threshold:
            return 'medium'
        return 'low'
    
    def _is_anomalous_pattern(self, metric: Metric) -> bool:
        """Detect anomalous patterns using statistical analysis."""
        # Simple anomaly detection - can be enhanced with ML
        if metric.name not in self.baseline:
            self.baseline[metric.name] = []
        
        self.baseline[metric.name].append(metric.value)
        
        # Keep only recent history
        if len(self.baseline[metric.name]) > 100:
            self.baseline[metric.name] = self.baseline[metric.name][-100:]
        
        # Check if current value deviates significantly from baseline
        if len(self.baseline[metric.name]) > 10:
            avg = sum(self.baseline[metric.name]) / len(self.baseline[metric.name])
            if abs(metric.value - avg) > avg * 0.5:  # 50% deviation
                return True
        
        return False
    
    def create_alert(self, anomaly: Dict):
        """Create alert for detected anomaly."""
        alert = {
            'id': len(self.alerts) + 1,
            'anomaly': anomaly,
            'created_at': datetime.now().isoformat(),
            'status': 'open',
            'assigned_to': 'remediation_agent'
        }
        self.alerts.append(alert)
        print(f"Alert created: {json.dumps(alert, indent=2)}")
    
    def monitor_loop(self, interval: int = 60):
        """Continuous monitoring loop."""
        print(f"Monitor Agent started. Checking every {interval} seconds...")
        
        while True:
            metrics = self.collect_metrics()
            self.metrics.extend(metrics)
            
            anomalies = self.analyze_metrics(metrics)
            
            for anomaly in anomalies:
                self.create_alert(anomaly)
            
            # Keep metrics history limited
            if len(self.metrics) > 10000:
                self.metrics = self.metrics[-5000:]
            
            time.sleep(interval)

if __name__ == "__main__":
    config = {"check_interval": 60}
    agent = MonitorAgent(config)
    agent.monitor_loop()