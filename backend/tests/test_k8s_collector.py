from app.k8s.collector import K8sClusterCollector

def test_mock_cluster_overview_structure():
    collector = K8sClusterCollector(is_mock=True)
    overview = collector.get_cluster_overview(cluster_id="test-01", name="Test Cluster")
    
    assert overview.cluster_id == "test-01"
    assert overview.name == "Test Cluster"
    assert overview.total_nodes > 0
    assert len(overview.nodes) == overview.total_nodes
    assert overview.ready_nodes <= overview.total_nodes
    assert overview.problematic_pods_count == len(overview.issues)
    assert len(overview.namespaces) > 0

def test_pod_issue_attributes():
    collector = K8sClusterCollector(is_mock=True)
    overview = collector.get_cluster_overview(cluster_id="test-01", name="Test Cluster")
    
    if len(overview.issues) > 0:
        first_issue = overview.issues[0]
        assert first_issue.pod_name is not None
        assert first_issue.namespace is not None
        assert first_issue.status in ["CrashLoopBackOff", "OOMKilled", "ImagePullBackOff", "Pending", "Error"]
