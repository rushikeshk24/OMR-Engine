from functools import lru_cache

from neo4j import Driver, GraphDatabase

from app.core.config import get_settings

# Node labels from spec.md §6.1 & OrgMind_Project_Specification.docx §6.1
NEO4J_NODE_LABELS = (
    "Person",
    "Team",
    "Decision",
    "Feature",
    "Project",
    "Vendor",
    "Document",
    "Message",
    "Topic",
    "Option",
)


@lru_cache
def get_neo4j_driver() -> Driver:
    """Create a cached Neo4j Bolt driver instance."""
    settings = get_settings()
    return GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )


def ensure_neo4j_constraints(driver: Driver | None = None) -> list[str]:
    """Create uniqueness constraints for core Neo4j node labels (spec.md §6.1)."""
    target = driver or get_neo4j_driver()
    executed: list[str] = []
    with target.session() as session:
        for label in NEO4J_NODE_LABELS:
            stmt = (
                f"CREATE CONSTRAINT {label.lower()}_id_unique IF NOT EXISTS "
                f"FOR (n:{label}) REQUIRE n.id IS UNIQUE"
            )
            session.run(stmt)
            executed.append(stmt)
    return executed


def check_neo4j_health() -> tuple[bool, str | None]:
    """Verify Neo4j Bolt connectivity."""
    try:
        driver = get_neo4j_driver()
        driver.verify_connectivity()
        return True, None
    except Exception as exc:
        return False, str(exc)
