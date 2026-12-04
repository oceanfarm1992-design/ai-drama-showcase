async function loadManifest() {
  const statusEl = document.getElementById("status");
  const listEl = document.getElementById("series-list");

  try {
    const res = await fetch(MANIFEST_URL, { cache: "no-store" });
    if (!res.ok) throw new Error(`Manifest fetch failed: ${res.status}`);
    const manifest = await res.json();
    renderEpisodes(manifest.episodes || []);
    statusEl.remove();
  } catch (err) {
    statusEl.textContent = "Couldn't load episodes right now. Check back soon.";
    console.error(err);
  }
}

function renderEpisodes(episodes) {
  const listEl = document.getElementById("series-list");

  // Group by series_title, newest episode first within each series
  const bySeries = new Map();
  for (const ep of episodes) {
    if (!bySeries.has(ep.series_title)) bySeries.set(ep.series_title, []);
    bySeries.get(ep.series_title).push(ep);
  }

  for (const [seriesTitle, eps] of bySeries) {
    const block = document.createElement("section");
    block.className = "series-block";

    // series_length is written as the latest episode number (the series is
    // open-ended), so show a count rather than a misleading "COMPLETE".
    const heading = document.createElement("h2");
    heading.textContent = seriesTitle;
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = `${eps.length} ${eps[0].image_url ? "PHOTOS" : "EPISODES"}`;
    heading.appendChild(badge);
    block.appendChild(heading);

    const grid = document.createElement("div");
    grid.className = "episode-grid";

    for (const ep of eps.sort((a, b) => b.episode_number - a.episode_number)) {
      grid.appendChild(renderCard(ep));
    }

    block.appendChild(grid);
    listEl.appendChild(block);
  }
}

function renderCard(ep) {
  const card = document.createElement("article");
  card.className = "episode-card";

  // Daily photos carry image_url; everything else is a video.
  let media;
  if (ep.image_url) {
    media = document.createElement("img");
    media.src = ep.image_url;
    media.alt = ep.alt_text || ep.title || "Ocean photo";
    media.loading = "lazy";
  } else {
    media = document.createElement("video");
    media.src = ep.video_url;
    media.controls = true;
    media.preload = "none";
    media.setAttribute("aria-label", ep.title || "Episode video");
  }

  const meta = document.createElement("div");
  meta.className = "episode-meta";
  // The search question + fact give each card the words people search for.
  const hook = ep.search_hook ? `${ep.search_hook[0].toUpperCase()}${ep.search_hook.slice(1)}?` : "";
  const byline = ep.narrator ? `with ${escapeHtml(ep.narrator)} · ` : "";
  meta.innerHTML = `
    <p class="ep-title">${escapeHtml(ep.title)}</p>
    ${hook ? `<p class="ep-hook">${escapeHtml(hook)}</p>` : ""}
    ${ep.learning_objective ? `<p class="ep-fact">${escapeHtml(ep.learning_objective)}</p>` : ""}
    <p class="ep-num">${byline}${ep.image_url ? "Photo" : "Episode"} ${ep.episode_number}${ep.image_url ? " · AI-generated picture" : ""}</p>
  `;
  card.appendChild(media);
  card.appendChild(meta);
  return card;
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str ?? "";
  return div.innerHTML;
}

loadManifest();
