// Song Maker: genre -> name -> [BPM, description for ACE-Step]
export const SONG_TEMPLATES = {
  House: {
    'Deep House': [122, 'Deep house, warm analog bassline, four on the floor kick, shuffled hi-hats, soft Rhodes chords, smooth late-night groove'],
    'Tech House': [126, 'Tech house, rolling groovy bassline, tight punchy drums, percussive loops, minimal stabs, club energy'],
    'Progressive House': [126, 'Progressive house, layered plucks, wide supersaw chords, driving bass, long emotional build, uplifting melodic drop'],
    'Future House': [126, 'Future house, metallic bouncy bass, crisp claps, short vocal chops, punchy sidechain, energetic drop'],
    'Tropical House': [110, 'Tropical house, marimba and flute plucks, soft kick, warm pads, relaxed sunny summer mood'],
    'Afro House': [121, 'Afro house, organic percussion, deep sub bass, hypnotic marimba, chanting textures, spiritual atmosphere'],
  },
  Trance: {
    'Uplifting Trance': [138, 'Uplifting trance, euphoric supersaw lead, rolling offbeat bass, wide pads, emotional breakdown, soaring climax'],
    'Progressive Trance': [132, 'Progressive trance, hypnotic arpeggios, deep driving bass, evolving pads, slow build, atmospheric'],
    'Vocal Trance': [136, 'Vocal trance, airy emotional female vocal, supersaw chords, plucked arpeggio, offbeat bass, big breakdown'],
    'Tech Trance': [140, 'Tech trance, hard driving kick, acid lead, dark stabs, relentless energy, tense breakdown'],
    Psytrance: [145, 'Psytrance, galloping sixteenth-note bassline, acid squelches, psychedelic effects, relentless driving kick'],
  },
  EDM: {
    'Festival EDM': [128, 'Festival EDM, big room, huge supersaw lead, punchy sidechained kick, long build-up with snare roll and risers, explosive drop'],
    'Future Bass': [150, 'Future bass, lush detuned supersaw chords, sidechain pumping, pitched vocal chops, half-time drums, emotional drop'],
    Dubstep: [140, 'Dubstep, half-time drums, heavy growling wobble bass, aggressive drop, cinematic intro'],
    'Drum and Bass': [174, 'Liquid drum and bass, fast breakbeat, deep reese bass, smooth pads, soulful piano'],
    Hardstyle: [150, 'Hardstyle, distorted pitched kick, screeching lead, euphoric melody, reverse bass, festival energy'],
    'Melodic Techno': [124, 'Melodic techno, dark arpeggiated synth, pulsing bass, wide cinematic pads, hypnotic slow evolution'],
  },
  Other: {
    'Lo-fi Beat': [80, 'Lo-fi hip hop, dusty drums, mellow jazz piano, vinyl crackle, warm bass, relaxed mood'],
    Synthwave: [105, 'Synthwave, 80s analog synths, gated reverb drums, pulsing bass, neon nostalgic mood'],
    Trap: [142, 'Trap, deep 808 bass, rapid hi-hat rolls, dark bells, hard snare, moody atmosphere'],
  },
};

// Lyric layouts, with the section tags ACE-Step reads
export const LYRIC_TEMPLATES = {
  'Club: verse, build, drop': '[Intro]\n\n[Verse]\n\n[Pre-Chorus]\n\n[Build]\n\n[Drop]\n\n[Breakdown]\n\n[Build]\n\n[Drop]\n\n[Outro]\n',
  'Pop: verse and chorus': '[Intro]\n\n[Verse 1]\n\n[Chorus]\n\n[Verse 2]\n\n[Chorus]\n\n[Bridge]\n\n[Chorus]\n\n[Outro]\n',
  'Hook only': '[Intro]\n\n[Chorus]\n\n[Drop]\n\n[Chorus]\n\n[Outro]\n',
};

// MIDI: what a template sets before the model writes the melody. `progression` holds scale degrees from 0.
export const MIDI_TEMPLATES = {
  'Deep House': { bpm: 122, mode: 'minor', root: 'F', style: 'edm', bass: 'offbeat', progression: [0, 5, 2, 6], temp: 0.7 },
  'Tech House': { bpm: 126, mode: 'minor', root: 'G', style: 'edm', bass: 'syncopated', progression: [0, 0, 0, 6], temp: 0.8 },
  'Progressive House': { bpm: 126, mode: 'major', root: 'F', style: 'edm', bass: 'pulse', progression: [3, 0, 4, 5], temp: 0.7 },
  'Festival EDM': { bpm: 128, mode: 'minor', root: 'F#', style: 'edm', bass: 'pulse', progression: [5, 6, 0, 0], temp: 0.8 },
  'Uplifting Trance': { bpm: 138, mode: 'minor', root: 'A', style: 'techno', bass: 'offbeat', progression: [0, 5, 2, 6], temp: 0.7 },
  'Progressive Trance': { bpm: 132, mode: 'minor', root: 'D', style: 'techno', bass: 'offbeat', progression: [0, 3, 5, 6], temp: 0.6 },
  Psytrance: { bpm: 145, mode: 'minor', root: 'E', style: 'techno', bass: 'rolling', progression: [0, 0, 0, 0], temp: 0.9 },
  'Melodic Techno': { bpm: 124, mode: 'minor', root: 'C', style: 'techno', bass: 'rolling', progression: [0, 0, 5, 6], temp: 0.7 },
  'Future Bass': { bpm: 150, mode: 'major', root: 'D', style: 'edm', bass: 'pulse', progression: [3, 4, 5, 0], temp: 0.9 },
  Synthwave: { bpm: 105, mode: 'minor', root: 'A', style: 'synthwave', bass: 'eighths', progression: [0, 5, 6, 4], temp: 0.6 },
  'Lo-fi': { bpm: 80, mode: 'major', root: 'C', style: 'lofi', bass: 'pulse', progression: [1, 4, 0, 5], temp: 0.6 },
};
