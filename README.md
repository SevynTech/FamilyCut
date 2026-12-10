# FamilyCut

FamilyCut helps parents decide what their children watch. It goes through a movie or an episode, points out the
scenes and lines you may want to know about first, lets you decide what happens to each one, and makes a
**FamilyCut Edition** with your choices applied. Each FamilyCut Edition sits next to the original in Plex as an
edition of its own, and the original is never changed.

Every family draws its lines in a different place. FamilyCut does not decide what is right for yours, and a flag is
not a judgement of the movie or of anyone in it: it is a question, and the answer is yours. Anything you are
comfortable with, you simply leave in.

Everything runs on your own PC. A local AI looks at the pictures and reads the subtitles; nothing is sent anywhere.

## Its sister program: ProfMute

FamilyCut works on scenes. The language is cleaned by [ProfMute](https://github.com/SevynTech/ProfMute), which comes
with FamilyCut and is also a program of its own: it mutes the words on your word list, or says a clean word in their
place in the actor's own voice. From FamilyCut's review screen, **Clean the language** opens ProfMute for that movie,
and the FamilyCut Edition then has both your scene choices and the cleaned language.

The two programs look and work the same, use the same Plex libraries, and show each other's work: every movie in the
list shows whether it has a FamilyCut Edition, a ProfMute Edition, or both. If you only want the language cleaned,
ProfMute on its own is all you need.

## What it points out

Sex scenes and nudity are always pointed out. Everything else is your choice, in **Settings > What to flag**, and
every choice about couples is made the same way for a man and a woman as for two men or two women:

| Kissing | A man and a woman | Two men or two women |
|---|---|---|
| Any kiss | off to start with | off to start with |
| A passionate or long kiss | on to start with | on to start with |

A passionate kiss is making out or kissing as part of sex; a long kiss goes on for 12 seconds or more. With "Any
kiss" ticked, an ordinary movie kiss is pointed out too.

| Also | To start with |
|---|---|
| Dialogue about a same-sex relationship or sexual orientation, including slurs | on |
| Sexual talk, whoever it is about | on |
| Provocative dancing or posing, even by one person | on |

For a line of dialogue you choose to cut it, mute a word, replace a word with another one, or leave it in. Love,
dating, marriage and ordinary swearing are not flagged as dialogue; the swearing is
[ProfMute](https://github.com/SevynTech/ProfMute)'s job.

Some parents want to see these first so they can choose the moment to talk about them with their children; others
are happy to leave them in, or turn them off altogether. All of that is the right use of FamilyCut. Every flag is
shown to you with pictures, the lines spoken and a player, and **nothing is cut until you choose to cut it.**

Changed your mind about a choice? Scan the movie again: what the AI saw and read is kept, so it is quick, and your
decisions for the scenes still flagged are kept too.

## How well it works

Be clear about what an AI can and cannot do:

- **Sex scenes, nudity and kissing** are found well: the AI looks at a picture every 3 seconds, then takes a
  closer look at anything it is unsure about, together with the pictures around it.
- **Who is in a scene** is harder to tell from a single picture, and the AI gets it wrong sometimes (a hug can look
  like an embrace). This is why you review every flag.
- **Dialogue** is read from the subtitles. Who is speaking is a guess, so every dialogue flag is checked a second
  time with the lines around it, and with the cast list from Plex when a Plex server is set.
- Something that happens in less than 3 seconds can be missed (a quick moment in the background of a crowd scene),
  and so can anything that is only heard, not shown or in the subtitles.

So: FamilyCut is a strong first pass that saves you watching every movie in advance, not a guarantee.

## What you need

- Windows 10 or 11, 64-bit
- An NVIDIA graphics card with at least 10 GB of memory (the AI runs on it)
- About 20 GB of free space for ProfMute and the AI models (downloaded the first time they are needed), plus room for
  the FamilyCut Editions
- English subtitles (an `.srt` file next to the movie, or inside it) for the dialogue check. Without them only the
  pictures are checked.

## Install

Download `FamilyCut-Setup-<version>.exe` from the [releases](https://github.com/SevynTech/FamilyCut/releases) and
run it. It installs for your Windows user only (no administrator rights needed), and it also:
- installs ProfMute (or updates it if yours is too old). ProfMute stays a program of its own, with its own Start
  menu entry, which you can use by itself too
- installs ffmpeg with winget, if it is not on your PC yet

The AI models are downloaded only when they are first needed: about 7 GB the first time you scan a movie (shared
with ProfMute's "Speak a clean word"), and ProfMute's speech models the first time you clean the language.

## Using it

1. **Settings**: tell FamilyCut where your Plex movie and TV libraries are, and where the editions should go (a
   "Movie editions" and a "TV editions" library; ProfMute uses the same ones). Optionally give your Plex server's
   address and token: then Plex is told about each new edition at once.
   The start screen lists your libraries, what has been done to each movie, and whether it already has a FamilyCut
   Edition or a ProfMute Edition. A movie outside your libraries can be added with **Add files...** or **Add
   folder...**.
2. **Scan**: pick one movie or many (Ctrl or Shift) and press Scan. Scans run one after another in the queue: 30-60
   minutes for a two-hour movie (longer when much of it needs a closer look). Tick "Shut down the PC when the
   queue is done" to scan overnight. To scan a whole library, set **Show** to "Not scanned", press Ctrl+A and Scan.
   In TV shows, picking a show or a season picks all its episodes.
3. **Review**: double-click a scanned movie. For each flag choose **Cut the scene**, **Replace a word**, **Mute a
   word** or **Leave it in**. Adjust where a cut starts and ends (it snaps to shot changes, where cuts look
   cleanest), choose how long the sound fades, and preview the cut.
4. **Clean the language** (optional): in the review screen, press **Clean the language (ProfMute)...**. ProfMute's
   own window opens with the movie filled in: it listens, asks about the words it is unsure of (you can listen to
   each), and shows you the transcript. Your word swaps from FamilyCut are already in it.
5. **Make**: press **Done: make the FamilyCut Edition** (or Make on the start screen; **Show** "Ready to make" lists
   every movie you have finished reviewing). The edition is written to your movie editions library as
   `Movie (Year) {edition-FamilyCut}.mkv`, with subtitles that follow the cuts.

## FamilyCut Editions

- The picture is encoded again (on the CPU by default: about the original's size; or on the graphics card, about
  twice as fast and twice as big, in Settings). HDR movies stay HDR.
- The sound fades out and back in at every cut, and stays exactly in step with the picture.
- Subtitles are moved to match the cuts; lines inside a cut are dropped.
- TV episodes go into `Show {edition-FamilyCut}\Season N\` in the TV editions library.
- In Plex, the original and the FamilyCut Edition are two editions of the same movie, each with its own watch
  progress, so the whole family can choose which one to play.

## Uninstalling

Your scans, choices and settings are kept unless you tick "Also remove my scans, choices and settings". If
FamilyCut installed ProfMute, you can tick "Also remove ProfMute" (it is unticked, because ProfMute also works on its
own). Your FamilyCut Editions and ProfMute Editions are never removed.

## License

MIT (see `LICENSE`). The programs and models it uses are listed in `THIRD-PARTY-NOTICES.md`.
