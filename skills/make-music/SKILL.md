---
name: make-music
description: Make original music for a video from a plain description (a hip hop beat for a gym reel, a calm background, an intro, a full song), with a free AI music app on Hugging Face, then trim it, level it, leave room for a line before the beat drops, and put it in the edit. Walks a first-time user through opening a free Hugging Face account. Use when the user says "make music", "make a beat", "I need a song or a soundtrack", or wants a track nobody else has.
---

# Make music

The engine is in this plugin's root (two levels up). Run `python -m editor <command>` from there. On a fresh
container run `bash scripts/setup.sh` once.

## 1. New music, or a ready track?

- They asked for new, original or very specific music → make it here.
- They only need a good background → `music-find` (see "Free music" in `skills/edit-video/SKILL.md`) is quicker and
  needs no account. It is also the fallback whenever a step below fails or the user does not want an account.

## 2. The brief

You need: style and mood, what it is for, the length, and vocals or none. Take what the user already said, fill the
rest yourself (instrumental, the length of the video plus 2 s, two versions) and say what you chose. Ask only when the
style itself is missing. Sung vocals only when they ask for a song; use their words, or show them yours first.

## 3. Hugging Face

The music app runs on Hugging Face. It is free, with a daily allowance that is larger when signed in.

**With the Hugging Face connector** (tools such as `hf_whoami` and `dynamic_space`): check `hf_whoami` once. Signed in
→ step 4A.

**The first time, with no connector or no sign-in,** tell the user why and how, in their language, then wait:

> To make you new music I use a free music app on Hugging Face. It needs a free account:
> 1. Open https://huggingface.co/join and sign up with your email. No card is needed.
> 2. Open the email they send you and confirm your address.
> 3. Tell me when you are in, and I will give you the words to paste.
>
> If you would rather not, I can pick a free ready-made track instead: no account needed.

- They sign up themselves. Never ask for their password, a code or a key, never sign up for them, and never tell them
  to pay or enter a card.
- "No thanks" → `music-find`, and write it in the profile under "Free services" so it is not offered again. Never
  hold up an edit for this: finish the video with a ready track and offer the new music after.
- Once they have the account, write that in the profile and skip these steps next time. Go on with 4B.
- Optional, for later: the connector lets you make the music for them. They open https://huggingface.co/settings/mcp
  while signed in, pick their app and follow the steps shown there.

The allowance (checked 31 December 2026: 5 minutes of computing a day on a free account, 40 on Pro, 2 with no
sign-in; it comes back 24 hours after first use) covers several short tracks. "Exceeded your runs limit" → say so
plainly, and offer to wait or use `music-find`. Never work around the limit, and never suggest paying to extend it.

## 4. Make it

Write the description in English: genre, tempo, drums, bass, lead instruments, mood, how it starts, "no vocals". For
example: "Aggressive trap hip hop gym beat, 145 BPM, distorted 808 bass, punchy kick, rolling hi-hats, dark brass, hits
hard from the first second, no vocals, loud clean mix". Describe the sound; never name an artist or a song to copy.

**A. With the connector:** run `Dlayy/ace-step-15-demo` (`view_parameters` first: apps change) through
`dynamic_space`. Send **every** parameter, the optional ones too, or it stops with "no value provided": `caption`,
`lyrics` (`[Instrumental]` for none), `instrumental`, `duration` (10-240), `bpm`, `keyscale` ("F minor"),
`timesignature` ("4"), `vocal_language` ("unknown"), `inference_steps` (8), `thinking` (true), `seed` (-1). Download
the file it links to straight away: links expire. If the app is gone, search Spaces for "ace-step" with the filter
`mcp-server`. Turn off any option that shares the track with a community.

**B. In the browser:** give the user https://huggingface.co/spaces/ACE-Music/Ace-Step-v1.5 and the description to paste,
with the length to choose. They press generate, download the file and send it to you.

**Which model:** ACE-Step, whose MIT licence allows commercial work. Not YuE2 or MusicGen (their models are for
non-commercial use), and not MiniMax Music for a business video unless the user has read its licence.

## 5. Get it ready

`python -m editor music-prep <file> <dir>/<name>.mp3 [--intro 3.3] [--length 30] [--title "..."]` cuts the silent ends,
sets -14 LUFS, fades the end and records the track in `<dir>/credits.json`. `file` can also be the saved text answer
of an app that packs its audio inside the text.

`--intro` puts a quiet, muffled stretch in front: a line or a shout goes there and the beat drops right after. Make it
the length of the line plus about 0.3 s. Two bars also work well (480 / BPM seconds).

You cannot hear music. Say what you measured (length, level, where it drops), send both versions, and let the user pick.

## 6. Put it in the video

- A talking video: `draft --music-dir <dir>`, or set `music.src` in `edit.json`. It ducks under speech by itself.
- A motion video: `motion <project> --scenes film.json --music <track>`: scenes change on the beat.
- A reel cut to the beat: `docs/presets/event-recap.md`. The first strong picture lands on the drop.

## Rules

- **Never copy a real person's voice** with AI, famous or not. For a known shout, the user sends a real clip as a file,
  or records it themselves. Tell them once that someone else's clip can get a post muted or removed, most of all on a
  business page.
- Do not pull songs or clips off YouTube, and do not use a released song as the bed: they add it in the app when posting.
- The licence lets them use the track, but do not promise that no platform will ever flag it. If they are asked
  whether the music was made with AI, the answer is yes.
- Never commit music.
