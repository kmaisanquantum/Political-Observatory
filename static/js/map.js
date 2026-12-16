/* Electorate boundary map (Leaflet 1.9.4, vendored). Geometry comes from the
   GeoJSON endpoint, so the map is empty until boundaries are imported and verified. */
(function () {
  function initMap(root) {
    const canvas = root.querySelector("[data-map-canvas]");
    const status = root.querySelector("[data-map-status]");
    if (!window.L) {
      status.textContent = "Map library failed to load.";
      return;
    }
    const map = L.map(canvas, { scrollWheelZoom: false }).setView([0, 0], 2);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 12,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);

    fetch(root.dataset.url, { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(function (collection) {
        const features = collection.features || [];
        if (!features.length) {
          status.textContent = "No verified boundaries have been imported yet.";
          return;
        }
        const layer = L.geoJSON(collection, {
          style: { color: "#0f766e", weight: 1.5, fillColor: "#14b8a6", fillOpacity: 0.18 },
          onEachFeature: function (feature, featureLayer) {
            const props = feature.properties || {};
            const link = props.url
              ? '<a class="underline" href="' + props.url + '">Open electorate</a>'
              : "";
            featureLayer.bindPopup("<strong>" + (props.name || "Electorate") + "</strong>" +
              (props.province ? "<br>" + props.province : "") + "<br>" + link);
          },
        }).addTo(map);
        map.fitBounds(layer.getBounds(), { padding: [20, 20] });
        status.textContent = features.length + " verified boundar" + (features.length === 1 ? "y" : "ies") + " shown.";
      })
      .catch(function () { status.textContent = "Could not load boundaries."; });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-map]").forEach(initMap);
  });
})();
