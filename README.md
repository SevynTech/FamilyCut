# FamilyCut

FamilyCut finds the scenes in your movies that you may not want your children to see, lets you decide what happens
to each one, and makes a **FamilyCut Edition** of the movie with those scenes cut out. With
[ProfMute](https://github.com/SevynTech/ProfMute) (which comes with it), the swearing is cleaned too. Each FamilyCut
Edition sits next to the original in Plex as an edition of its own.

Everything runs on your own PC. A local AI looks at the pictures and reads the subtitles; nothing is sent anywhere.

**The AI only suggests. You decide every cut.** Every flagged scene is shown to you with pictures, the lines spoken
and a player, and nothing is cut until you say so.

## What it flags

Always:
- sex scenes, and nudity (with or without kissing)
- two men or two women kissing
- dialogue about a same-sex couple (a man talking about his husband or boyfriend, a woman about her wife or
  girlfriend)
- talk about being gay, lesbian or bisexual (someone saying they or another person is, coming out, slurs for gay
  people). For each line you choose: cut it, mute the word, or replace it with another word

By choice, in **Settings > What to flag** (both on to start with):
- passionate kissing between a man and a woman: making out, kissing as part of sex, or a kiss that goes on for 12
  seconds or more (an ordinary movie kiss is not flagged)
- provocative dancing or posing, even by one person: stripping, pole or lap dancing, grinding, posing in lingerie

## How well it works

Be clear about what an AI can and cannot do:

- **Sex scenes, nudity and kissing** are found well: the AI looks at a picture every 3 seconds, then takes a
  closer look at anything suspicious together with the pictures around it.
- **Whether two people are both men or both women** is harder to tell from a single picture, and it gets this wrong
  sometimes (a hug can look like an embrace). This is why you review every flag.
- **Dialogue** is read from the subtitles. Who is speaking is a guess, so every dialogue flag is checked a second
  time with the lines around it, and with the cast list from Plex when a Plex server is set.
- Something that happens in less than 3 seconds can be missed (a quick kiss in the background of a crowd, like the
  one in the final celebration of *Star Wars: The Rise of Skywalker*), and so can anything that is only heard, not
  shown or in the subtitles.

So: FamilyCut is a strong first pass that saves you watching every movie in advance, not a guarantee.

## What you need

- Windows 10 or 11, 64-bit
- An NVIDIA graphics card with at least 10 GB of memory (the AI runs on it)
- About 20 GB of free space for ProfMute and the AI models (downloaded the first time they are needed), plus room for the
  FamilyCut Editions
- English subtitles (an `.srt` file next to the movie, or inside it) for the dialogue check. Without them only the
  pictures are checked.

## Install

Download `FamilyCut-Setup-<version>.exe` from the [releases](https://github.com/SevynTech/FamilyCut/releases) and
run it. It installs for your Windows user only (no administrator rights needed), and it also:
- installs ProfMute (or updates it if yours is too old). ProfMute stays a program of its own, which you can use by
  itself too
- installs ffmpeg with winget, if it is not on your PC yet

The AI models are downloaded only when they are first needed: about 7 GB the first time you scan a movie (shared
with ProfMute's "Speak a clean word"), and ProfMute's speech models the first time you clean the language.

## Using it

1. **Settings**: tell FamilyCut where your Plex movie and TV libraries are, and where the editions should go (a
   "Movie editions" and a "TV editions" library; ProfMute uses the same ones). Optionally give your Plex server's
   address and token: then Plex is told about each new edition at once.
   The start screen lists your libraries, what has been done to each movie, and whether it already has a FamilyCut
   Edition or a ProfMute Edition (ProfMute's list shows the same two columns). A movie outside your libraries can be
   added with **Add files...** or **Add folder...**.
2. **Scan**: pick one movie or many (Ctrl or Shift) and press Scan. Scans run one after another in the queue: 30-60
   minutes for a two-hour movie (longer when much of it needs a closer look). Tick "Shut down the PC when the
   queue is done" to scan overnight. To scan a whole library, set **Show** to "Not scanned", press Ctrl+A and Scan.
   In TV shows, picking a show or a season picks all its episodes.
3. **Review**: double-click a scanned movie. For each flagged scene choose **Cut the scene**, **Replace a word**,
   **Mute a word** or **Leave it in**. Adjust where the cut starts and ends (it snaps to shot changes, where cuts look
   cleanest), choose how long the sound fades, and preview the cut.
4. **Clean the language**: in the review screen, press **Clean the language (ProfMute)...**. ProfMute's own window
   opens with the movie filled in: it listens, asks about the words it is unsure of (you can listen to each), and
   shows you the transcript. Your word swaps from FamilyCut are already in it.
5. **Make**: press **Done: make the FamilyCut Edition** (or Make on the start screen; **Show** "Ready to make" lists
   every movie you have finished reviewing). The edition is written to your movie editions library as
   `Movie (Year) {edition-FamilyCut}.mkv`, with subtitles that follow the cuts.

The original movie is never changed.

## FamilyCut Editions

- The picture is encoded again (on the CPU by default: about the original's size; or on the graphics card, about
  twice as fast and twice as big, in Settings). HDR movies stay HDR.
- The sound fades out and back in at every cut, and stays exactly in step with the picture.
- Subtitles are moved to match the cuts; lines inside a cut are dropped.
- TV episodes go into `Show {edition-FamilyCut}\Season N\` in the TV editions library.

## Uninstalling

Your scans, choices and settings are kept unless you tick "Also remove my scans, choices and settings". If
FamilyCut installed ProfMute, you can tick "Also remove ProfMute" (it is unticked, because ProfMute also works on its
own). Your FamilyCut Editions and ProfMute Editions are never removed.

## License

MIT (see `LICENSE`). The programs and models it uses are listed in `THIRD-PARTY-NOTICES.md`.
