-- Every gold column needs a description and a declared aggregation (config.meta.aggregation).
-- The contract already guarantees that every column is listed in _gold.yml.
{% set missing = [] %}
{% if execute %}
  {% for node in graph.nodes.values() if node.resource_type == 'model' and node.fqn[1] == 'gold' %}
    {% if not node.description %}{% do missing.append(node.name) %}{% endif %}
    {% if not node.config.contract.enforced %}{% do missing.append(node.name ~ ' (contract)') %}{% endif %}
    {% for column in node.columns.values() %}
      {% if not column.description or not column.config.meta.get('aggregation') %}
        {% do missing.append(node.name ~ '.' ~ column.name) %}
      {% endif %}
    {% endfor %}
  {% endfor %}
{% endif %}
SELECT problem
FROM (SELECT unnest({{ missing }}::VARCHAR[]) AS problem)
