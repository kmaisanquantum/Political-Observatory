/* Relationship graph (Cytoscape). Data comes from /api/graph/ as JSON. */
(function () {
  const COLOURS = {
    verified: "#0f766e",
    reported: "#b45309",
    analytical: "#6d28d9",
    unverified: "#b91c1c",
  };

  function initGraph(root) {
    if (!window.cytoscape) {
      root.innerHTML = '<p class="p-4 text-sm text-ink-600">Graph library failed to load.</p>';
      return;
    }
    const url = root.dataset.url;
    const container = root.querySelector("[data-cy]");
    const status = root.querySelector("[data-graph-status]");
    const controls = root.querySelector("[data-graph-controls]");
    const inline = root.dataset.inline === "1" ? JSON.parse(root.dataset.payload || "{}") : null;

    const cy = cytoscape({
      container: container,
      elements: [],
      style: [
        {
          selector: "node",
          style: {
            "background-color": "#1e293b",
            label: "data(label)",
            color: "#0f172a",
            "font-size": 9,
            "text-valign": "bottom",
            "text-margin-y": 4,
            width: 18,
            height: 18,
          },
        },
        {
          selector: "edge",
          style: {
            width: "mapData(strength, 1, 5, 1, 4)",
            "line-color": "data(colour)",
            "target-arrow-color": "data(colour)",
            "target-arrow-shape": "data(arrow)",
            "curve-style": "bezier",
            opacity: 0.8,
          },
        },
        { selector: "node:selected", style: { "background-color": "#b91c1c", width: 26, height: 26 } },
      ],
      layout: { name: "cose", animate: false, padding: 30 },
      wheelSensitivity: 0.2,
    });

    function render(payload) {
      cy.elements().remove();
      const edges = (payload.edges || []).map(function (edge) {
        return {
          data: Object.assign({}, edge.data, {
            colour: COLOURS[edge.data.claim_basis] || "#475569",
            arrow: edge.data.directional ? "triangle" : "none",
          }),
        };
      });
      cy.add((payload.nodes || []).concat(edges));
      cy.layout({ name: "cose", animate: false, padding: 30 }).run();
      const meta = payload.meta || {};
      status.textContent = meta.node_count
        ? meta.node_count + " people · " + meta.edge_count + " documented links" +
          (meta.include_pending ? " · including unreviewed records" : "")
        : "No documented relationships match this filter.";
    }

    function load() {
      const params = new URLSearchParams();
      if (controls) {
        const evidence = controls.querySelector("[name=evidence]").value;
        const type = controls.querySelector("[name=type]").value;
        if (evidence) params.set("evidence", evidence);
        if (type) params.set("type", type);
      }
      if (root.dataset.person) {
        params.set("person", root.dataset.person);
        params.set("depth", root.dataset.depth || "2");
      }
      const target = url + "?" + params.toString();
      status.textContent = "Loading…";
      fetch(target, { headers: { Accept: "application/json" } })
        .then(function (response) { return response.json(); })
        .then(render)
        .catch(function () { status.textContent = "Could not load the graph."; });
    }

    cy.on("tap", "node", function (event) {
      const target = event.target.data("url");
      if (target) window.location.href = target;
    });

    if (inline) {
      render(inline);
    } else {
      load();
    }
    if (controls) {
      controls.addEventListener("change", load);
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-graph]").forEach(initGraph);
  });
})();
