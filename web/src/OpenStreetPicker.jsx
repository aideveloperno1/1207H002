import React, { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

const cityHall = [37.5665, 126.9780];

function marker(point, selected) {
  return L.marker([point.lat, point.lng], {
    title: point.name || point.address || "선택한 위치",
    alt: point.name || point.address || "선택한 위치",
    interactive: !selected,
    keyboard: !selected,
    zIndexOffset: selected ? 100 : 0,
    icon: L.divIcon({
      className: selected ? "picker-pin is-selected" : "picker-pin",
      iconSize: [24, 24],
      iconAnchor: [12, 24],
    }),
  });
}

export default function OpenStreetPicker({ point, places, onPlace, onLocation, label }) {
  const container = useRef(null);
  const mapRef = useRef(null);
  const tilesRef = useRef(null);
  const [tilesMissing, setTilesMissing] = useState(false);

  useEffect(() => {
    const node = container.current;
    const map = L.map(node, { scrollWheelZoom: false });
    mapRef.current = map;
    const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    });
    tilesRef.current = tiles;
    tiles.on("tileload", () => setTilesMissing(false));
    tiles.on("load", () => setTilesMissing(!node.querySelector(".leaflet-tile-loaded")));
    tiles.addTo(map);
    const observer = new ResizeObserver(() => map.invalidateSize());
    observer.observe(node);
    return () => {
      observer.disconnect();
      tiles.off();
      map.remove();
      mapRef.current = null;
      tilesRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    const select = ({ latlng }) => onLocation(latlng.lat, latlng.lng);
    map.on("click", select);
    return () => map.off("click", select);
  }, [onLocation]);

  useEffect(() => {
    const map = mapRef.current;
    const pins = L.layerGroup().addTo(map);
    for (const place of places) {
      if (point?.lat === place.lat && point?.lng === place.lng) continue;
      marker(place, false).on("click", () => onPlace(place)).addTo(pins);
    }
    if (point) {
      marker(point, true).addTo(pins);
      map.setView([point.lat, point.lng], Math.max(map.getZoom() || 0, 16), { animate: false });
    } else if (places.length) {
      map.fitBounds(places.map(p => [p.lat, p.lng]), { padding: [28, 28], maxZoom: 16, animate: false });
    } else if (!Number.isFinite(map.getZoom())) {
      map.setView(cityHall, 14);
    }
    return () => pins.remove();
  }, [point, places, onPlace]);

  return <>
    <div className="kakao-canvas street-picker" role="region" aria-label={label} ref={container} />
    {tilesMissing && <p role="status">지도 배경을 불러오지 못했습니다. 주소 검색은 계속 이용할 수 있습니다.{" "}
      <button type="button" className="link" onClick={() => tilesRef.current?.redraw()}>지도 다시 불러오기</button>
    </p>}
  </>;
}
