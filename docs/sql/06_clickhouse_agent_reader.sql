-- Read-only account used by the RCA Agent.
-- Rotate the password and restrict the source network in production.
CREATE USER IF NOT EXISTS devops_agent
    IDENTIFIED WITH plaintext_password BY 'devops_agent_readonly'
    SETTINGS readonly = 1;

GRANT SELECT ON devops.* TO devops_agent;
