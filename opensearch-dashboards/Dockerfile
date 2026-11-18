FROM opensearchproject/opensearch-dashboards:3

# Keep the bundled demo security configuration and enable the Assistant UI.
RUN printf '\nassistant.chat.enabled: true\nobservability.query_assist.enabled: true\n' >> /usr/share/opensearch-dashboards/config/opensearch_dashboards.yml
