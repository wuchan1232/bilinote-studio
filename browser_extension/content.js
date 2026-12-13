// Injected once into the active tab's isolated world. No page messaging or network.
(() => {
  const parts = document.querySelectorAll('#multi_page .list-box li, .video-pod__list .simple-base-item').length
  const info = {href:location.href,title:(document.querySelector('h1')?.innerText || document.title).trim().slice(0,180),
    collection:parts > 1 || !!document.querySelector('ytd-playlist-panel-renderer:not([hidden])'),
    tracks:[],rows:null}
  try {
    const video = document.querySelector('video')
    if (!video || !Number.isFinite(video.duration) || video.duration <= 0) return info
    for (const track of Array.from(video.textTracks)) {
      if (!['captions','subtitles'].includes(track.kind)) continue
      info.tracks.push(track.language || 'und')
      if (track.mode !== 'showing' || !track.cues?.length || track.cues.length > 10000) continue
      const rows = []
      let size = 0
      for (const cue of Array.from(track.cues)) {
        const text = cue.getCueAsHTML().textContent.trim()
        size += text.length
        if (size > 300000) return info
        if (text) rows.push({start:cue.startTime,end:cue.endTime,text})
      }
      // Do not substitute a live/sliding caption window for a full transcript.
      if (rows.length && rows[0].start < Math.min(30,video.duration*.15) &&
          Math.abs(rows.at(-1).end-video.duration) < Math.min(30,video.duration*.15)) {
        return {...info, rows, language:track.language || 'und'}
      }
    }
  } catch { return info }
  return info
})()
