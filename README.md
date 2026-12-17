# FamilyCut

**FamilyCut was coded 100% by AI. I did not write any of the code myself.**

FamilyCut helps parents decide what their children watch. It goes through a movie or an episode, points out the
scenes and lines you may want to know about first, lets you decide what happens to each one, and makes a
**FamilyCut Edition** with your choices applied. The edition is saved where you choose (see
[Where the editions go](#where-the-editions-go)), and the original is never changed.

Every family draws its lines in a different place. FamilyCut does not decide what is right for yours, and a flag is
not a judgement of the movie or of anyone in it: it is a question, and the answer is yours. Anything you are
comfortable with, you simply leave in.

Everything runs on your own PC. A local AI looks at the pictures and reads the subtitles; nothing about your movies
is sent anywhere. FamilyCut goes online to download the AI and the libraries it runs on, and, only if you choose to
set them, to reach your own Plex or Jellyfin server and an ntfy server for notifications (see
[What it connects to](#what-it-connects-to)).

![FamilyCut's review screen: the flagged scenes on the left, the player with the cut in red on its bar, and the choice for the scene on the right](docs/familycut-review.png)

*The review screen. The movie in these pictures is a short demo made for them; the titles in the list are made up.*

## The three programs together

ProfMute, FamilyCut and SubSync are made to work together, and each one also works on its own.

| Program | What it does | What it gives you |
|---|---|---|
| **[SubSync](https://github.com/SevynTech/SubSync)** | Puts a movie's subtitles in step with it | The same subtitle file, fixed |
| **[ProfMute](https://github.com/SevynTech/ProfMute)** | Mutes the swearing, or says a clean word in its place in the actor's own voice | A ProfMute Edition, with clean subtitles |
| **FamilyCut** | Points out the scenes and lines a parent may want to know about, and cuts the ones you choose | A FamilyCut Edition, with the language cleaned by ProfMute |

**How they hand work to each other**

- FamilyCut has SubSync put the subtitles in step before a scan reads them, so the dialogue flags land on the right
  lines.
- FamilyCut's **Clean the language** sends ProfMute one movie or a whole batch. Your answers in ProfMute come back to
  FamilyCut, so each FamilyCut Edition has both your scene choices and the clean language. When you cut nothing,
  it is still a FamilyCut Edition: ProfMute writes it with the picture copied as it is, so it takes minutes.
- ProfMute has SubSync fix the subtitles right after Whisper has listened to the movie, using the words Whisper heard,
  so the movie is not listened to twice.
- Either program's SubSync step can be turned off in its Settings.

A movie through all three: **Scan** in FamilyCut (SubSync first), **Review** the flagged scenes, **Clean the
language** (ProfMute), then **Make** the FamilyCut Edition.

**What they share**

- They look and work the same: the same list of movies and TV shows, the same **Show** filter, and Ctrl+A to pick
  every movie showing.
- The same queue under the list: **Remove** takes out jobs that have not started, and **Stop the running job**
  stops the one running. It asks whether to stop just that job (the queue goes on with the next) or the whole queue.
- The same **Shut down the PC when the queue is done** box under the queue. Windows gives two minutes' notice
  (`shutdown -a` stops it). ProfMute shuts down once everything it can do without you is done: if questions or
  transcripts are waiting for you, it saves where it is, and the next time you start ProfMute (or FamilyCut, for
  its movies) it reminds you and offers to carry on. Nothing is lost if you skip the reminder. Rest the mouse on the
  box for the whole story.
- Their lists show each other's work. FamilyCut's and ProfMute's lists both have a column for each program's
  editions, and a **SubSync** column with what SubSync last made of each movie's subtitles, whichever program ran it.
- Settings are typed in once. Until you set its own, FamilyCut uses ProfMute's Plex libraries, Plex server and ntfy
  notifications, and SubSync uses FamilyCut's or ProfMute's libraries and ntfy.
- They take turns on the graphics card: FamilyCut's queue waits while ProfMute is open, and SubSync's Thorough is
  best run when the other two are not busy.

**What installs what**

- FamilyCut's installer also installs ProfMute and SubSync, or updates them if yours are too old.
- ProfMute's installer also installs SubSync.
- SubSync's installer installs only SubSync.
- Each uninstaller offers to remove the programs its installer put on your PC. Those boxes start unticked, so the
  other programs keep working. Your editions and subtitle files are never removed.

ProfMute never needs FamilyCut, and SubSync needs neither of them.

## Its sister program: ProfMute

FamilyCut works on scenes. The language is cleaned by [ProfMute](https://github.com/SevynTech/ProfMute), which comes
with FamilyCut and is also a program on its own: it mutes the words on your word list, or says a clean word in their
place in the actor's own voice. **Clean the language** opens ProfMute for the movies you picked (or, from a review
screen, for that movie), and each FamilyCut Edition then has both your scene choices and the cleaned language.

The two programs look and work the same, use the same Plex libraries, and show each other's work: every movie in the
list shows whether it has a FamilyCut Edition, a ProfMute Edition, or both. If you only want the language cleaned,
ProfMute on its own is all you need.

**When there is nothing to cut.** You may scan a movie, find no scene you want to cut, and still want the swearing
gone. Leave the scenes in, clean the language, and press Make as usual: it is still a **FamilyCut Edition**, named
and placed like any other. With nothing cut, the only change is the language, so ProfMute writes it with the picture
copied as it is instead of encoded again: minutes instead of a long encode. Its clean subtitles are written next to
it, and the movie's own English subtitle tracks are left out of it, as they would still show the words; its forced
English subtitles (the lines shown for scenes in another language) are kept when they are text, with each swear
replaced by a clean word so the line still makes sense ("Get the hell out" -> "Get the heck out"; see ProfMute's
README for how the word is chosen).
With nothing cut and the language not cleaned, there is nothing to make, and FamilyCut says so.

## Another sister: SubSync

The dialogue flags are only as good as the subtitles' timing. Subtitles that are a few seconds early or late, or made
for another cut of the movie (an extended edition, a director's cut, where whole scenes come and go), put the flags
in the wrong places, or on lines the movie does not even have. [SubSync](https://github.com/SevynTech/SubSync)
fixes that: it comes with FamilyCut and is also a program on its own.

Before a scan reads the subtitles, SubSync puts the subtitle file next to the movie in step: about a minute, or a few
more when it has to listen with Whisper (subtitles from another cut). The scan's messages say what it did. **Put the
subtitles in step with the movie first (SubSync)** in **Settings > What to flag** turns it off; it is on to start
with. SubSync changes the subtitle file itself; whether it keeps the original as `Movie.en.srt.original` is set in
SubSync's own window (off to start with).

FamilyCut keeps its own copy of the subtitles each scan read, in its work folder, and the review screen and the
FamilyCut Edition use that copy. So when a movie's subtitle file changes after its scan (SubSync fixed it, or you
downloaded a better one), the flags you are reviewing stay on the lines they were found on. Scan the movie again to
use the new file; your choices for scenes still flagged are kept.

## What it points out

Sex scenes and nudity are always pointed out. Everything else is a choice in **Settings > What to flag**, and every
choice starts switched on, so nothing is missed until you decide otherwise. Every choice about couples is made the
same way for a man and a woman as for two men or two women:

| Kissing | A man and a woman | Two men or two women |
|---|---|---|
| Any kiss | on | on |
| A passionate or long kiss | on | on |

A passionate kiss is making out or kissing as part of sex; a long kiss goes on for 12 seconds or more. Untick "Any
kiss" to let ordinary movie kisses through while still pointing out the passionate or long ones.

| Also | To start with |
|---|---|
| Dialogue about a same-sex relationship or sexual orientation, including slurs | on |
| Sexual talk, whoever it is about | on |
| Provocative dancing or posing, even by one person | on |

Sexual talk includes a line that only says or hints that two people slept together, in plain words or slang ("I
slept with her", "screwing her", "got laid"), and innuendo. A line whose words clearly mean something else ("don't
screw this up", "a bang-up job") is left out.

For a line of dialogue you choose to cut it, mute a word, replace a word with another one, or leave it in. Love,
dating, marriage and ordinary swearing are not flagged as dialogue; the swearing is ProfMute's job.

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
  time with the lines around it, and with the cast list from Plex or Jellyfin when a server is set.
- Something that happens in less than 3 seconds can be missed (a quick moment in the background of a crowd scene),
  and so can anything that is only heard, not shown or in the subtitles.

So: FamilyCut is a strong first pass that saves you watching every movie in advance, not a guarantee.

## What you need

- Windows 10 or 11, 64-bit
- An NVIDIA graphics card with at least 10 GB of memory (the AI runs on it)
- About 20 GB of free space for ProfMute and the AI models (downloaded the first time they are needed), plus room for
  the editions
- English subtitles (an `.srt` file next to the movie, or inside it) for the dialogue check. Without them only the
  pictures are checked.

## Install

Download `FamilyCut-Setup-<version>.exe` from the [releases](https://github.com/SevynTech/FamilyCut/releases) and
run it. It installs for your Windows user only (no administrator rights needed), and it also:
- installs ProfMute (or updates it if yours is too old). ProfMute stays a program on its own, with its own Start
  menu entry, which you can use by itself too
- installs SubSync the same way (about 1.5 GB of libraries). Both get a desktop shortcut unless you untick it
- installs ffmpeg with winget, if it is not on your PC yet

The AI models are downloaded only when they are first needed: about 7 GB the first time you scan a movie (shared
with ProfMute's "Speak a clean word"), and ProfMute's speech models the first time you clean the language.

Windows may show "Windows protected your PC" because the file is not signed. Choose **More info**, then
**Run anyway**.

## Using it

![FamilyCut's start screen: the movie library with each movie's status, flags, choices, SubSync column and editions, the buttons and the queue on the right](docs/familycut-main.png)

1. **Settings**: choose your media server (Plex or Jellyfin), tell FamilyCut where your movie and TV libraries are,
   and where the editions should go (see [Where the editions go](#where-the-editions-go)). Optionally set your
   server's address (see [Plex or Jellyfin server](#plex-or-jellyfin-server)).
   The start screen lists your libraries, what has been done to each movie, what SubSync last made of its subtitles
   (the **SubSync** column: "In sync", "Fixed", "Out of sync" or "Not sure", empty when SubSync has not looked at
   them), and whether it already has a FamilyCut Edition or a ProfMute Edition. A movie outside your libraries can
   be added with **Add files...** or **Add folder...**.
2. **Scan**: pick one movie or many (Ctrl or Shift) and press Scan. Scans run one after another in the queue: 30-60
   minutes for a two-hour movie (longer when much of it needs a closer look). Tick "Shut down the PC when the
   queue is done" to scan overnight (Windows gives two minutes' notice; `shutdown -a` stops it). To scan a whole
   library, set **Show** to "Not scanned", press Ctrl+A and Scan. In TV shows, picking a show or a season picks
   all its episodes. The queue takes more at any time: pick another movie while it runs and press Scan (or Make)
   again, and it joins the end of the queue. The messages below the list show what each job is doing (drag the
   divider to give them more room).
   [Notifications](#notifications) can tell your phone when each scan is done or the queue is finished.
3. **Review**: double-click a scanned movie. For each flag choose **Cut the scene**, **Replace a word**, **Mute a
   word** or **Leave it in**. Adjust where a cut starts and ends (it snaps to shot changes, where cuts look
   cleanest), choose how long the sound fades (or None, for no fade), and preview the cut. When flags overlap, a
   cut wins: the part of a scene that another flag cuts is striped on the bar, and a note says so (two overlapping
   cuts are made as one). Make a choice for that flag anyway: until every flag has one, the movie is not counted as
   reviewed, and the choice holds if the other cut changes later. For **Replace a word** or **Mute a word**, click
   the word under "What was said"; Ctrl- or Shift-click to take more words (the words in between come too, as one
   phrase replaces them), and Ctrl-click the first or last picked word to take it off. A scene you leave in is grey
   on the bar, a cut red. When two cuts leave less than 5 seconds of movie between them,
   a note says so, and **Join with that cut** makes them one cut. Ctrl-click (or Shift-click) more flags in the list
   to see all their cuts on the bar at once: it then runs from the first picked cut to the last, **Play the scene**
   plays all of it. Your choices go to one of them at a time: the one shown in **Changing** under the scene's title
   (the one you clicked last, to start with), bold in the list, its cut with a white edge on the bar. Pick another
   there to change it instead; the others stay picked.

   **Flags of your own**, for what the scan missed or for more than one change around a scene:
   - **Add a cut...** adds a cut wherever you like: at the spot the player is on, or at a time you type (1:24:30). It
     starts 5 seconds long; set where it starts and ends as for any cut. Add as many as you need.
   - **Change a word in the picked line**: click a line under "What was said", press the button, then choose
     **Replace a word** or **Mute a word** and click the word. That way a flag can be cut and a word in a line just
     after the cut replaced too: the word change is a flag of its own, next to the cut.

   Your own flags are listed with the others ("your cut", "your word change"), are kept when the movie is scanned
   again, and **Remove this flag** takes one away.

   Your choices are saved as you go: press **Done: back to the movie list** to review the next movie, and come back
   to this one any time.
4. **Clean the language** (optional): pick the movies you have reviewed on the start screen and press **Clean the
   language...** (or, for one movie, **Clean the language (ProfMute)...** in its review screen). ProfMute's own window
   opens with those movies in its queue. Press Start there: it listens to each movie (you can walk away), then asks
   all its questions together (you can listen to each), then shows you each movie's transcript. Your word swaps from
   FamilyCut (husband -> spouse, for example) are already in them. Each movie is done in FamilyCut as soon as its
   transcript is checked, so if you stop halfway, the ones you finished stay finished. ProfMute uses the graphics
   card too, so the queue waits while ProfMute is open.
5. **Make**: press **Done: make the FamilyCut Edition** (or Make on the start screen; **Show** "Ready to make" lists
   every movie you have finished reviewing). The edition is written as `Movie (Year) {edition-FamilyCut}.mkv`, with
   subtitles that follow the cuts (`Movie (Year) {edition-FamilyCut}.en.srt`, with the language cleaned too).
   To look over what ProfMute muted in it afterwards, press **Clean the language (ProfMute)...** again and then
   **Review...** in ProfMute's window: every word muted or said differently, and every one left in, with why, and
   each spot to hear in the FamilyCut Edition or in the original.

![Replacing words: "a locked bedroom door" picked under What was said, with "a big bowl of popcorn" to say instead](docs/familycut-words.png)

*Replace a word: the picked words are highlighted, and ProfMute says the new ones in the actor's voice.*

![Several flags picked: all their cuts on the bar, and the Changing box under the scene's title](docs/familycut-several.png)

*Several flags picked with Ctrl-click: their cuts are all on the bar, and **Changing** says which one your choices go to.*

**A whole batch, start to finish:** scan them all (overnight if you like), review them all, pick them all and press
**Clean the language...**, then pick them all and press **Make the FamilyCut Edition**. To pick them all, set
**Show** to "Ready to make", click a movie and press Ctrl+A: that picks every movie showing, and no others. Review
before you clean the language: a word swap chosen afterwards is not in ProfMute's check, and that movie's language
needs cleaning again.

**A movie you don't want an edition of:** pick it (or several) and press **Forget the scan...**. Its flags, your
choices and its language check are deleted, and it shows as "Not scanned" again, so it is out of "To review". The
movie itself and any edition already made are not touched. A scan you stopped partway shows as "Scan stopped" (it
goes on where it stopped when you scan again, and **Show** "Not scanned" includes it); **Forget the scan...**
deletes what it has done so far, so a new scan starts from the beginning.

**Movies you mean to scan:** pick them and press **Mark as planned**. Their status reads "Planned" and **Show**
"Planned" lists them, so you can come back to them; that is all it does. The button reads **Not planned** when
everything picked is planned already, to take the mark off. A planned movie loses the mark once it is scanned.

## Where the editions go

You choose. In **Settings > Libraries**, set a **Movie editions** and a **TV editions** folder (a "Clean Movies" and a
"Clean TV Shows" library, for example), and every edition goes there by itself:

```
Movies\Iron Man (2008)\Iron Man (2008).mkv
  ->  Clean Movies\Iron Man (2008)\Iron Man (2008) {edition-FamilyCut}.mkv
TV Shows\1883\Season 1\1883 S01E01 1883.mkv
  ->  Clean TV Shows\1883 {edition-FamilyCut}\Season 1\1883 S01E01 1883.mkv
```

**Rather keep each edition with its original?** Leave both folders empty, and each edition goes in the same folder
as its original movie:

```
Movies\Iron Man (2008)\Iron Man (2008).mkv
Movies\Iron Man (2008)\Iron Man (2008) {edition-FamilyCut}.mkv
```

Plex then lists the two together as one movie with two editions. An episode can't sit beside its original that way,
because Plex keeps editions for whole shows: its edition goes in a `Show {edition-FamilyCut}` folder next to the
show's own folder. ProfMute uses the same folders for its ProfMute Editions, so both programs put their editions in
the same place.

The `{edition-FamilyCut}` part of the name is Plex's edition tag. In its own library, the edition shows up as the
movie with "FamilyCut" as its edition; kept in the same library as the original, Plex lists the two together as
editions of one movie, each with its own watch progress, so everyone can choose which one to play. Plex keeps
editions for whole shows, not single episodes, so for TV the tag is on the show's folder.

### With Jellyfin

New, and **not tested on a Jellyfin server yet**, because I don't have one. If you try it, please tell me how it
went in an [issue](https://github.com/SevynTech/FamilyCut/issues).

Choose **Jellyfin** as the media server (**Settings > Libraries**). Jellyfin has no edition tags: it lists the files in a movie's
folder named `<the folder's name> - <label>` as versions of that movie. So with Jellyfin chosen, ProfMute and
FamilyCut name their editions that way:

```
Movies\Iron Man (2008)\Iron Man (2008).mkv
  ->  Clean Movies\Iron Man (2008)\Iron Man (2008) - FamilyCut.mkv
TV Shows\1883\Season 1\1883 S01E01 1883.mkv
  ->  Clean TV Shows\1883\Season 1\1883 S01E01 1883 - FamilyCut.mkv
```

Without an editions library, the edition goes in the same folder as its original (an episode: in its season
folder), and Jellyfin offers it as a version of the movie labelled "FamilyCut". For that, the original has to be named
like its folder too (`Iron Man (2008).mkv`, or `Iron Man (2008) - 1080p.mkv`); otherwise Jellyfin lists them as two
movies. Editions made before keep their names, and both programs find editions in either naming.

**Deleting editions.** You can delete editions whenever you like, one or all of them, for example to start fresh.
FamilyCut looks for them again when you switch back to its window (or press F5), so the edition columns show what is
really there, and a movie whose FamilyCut Edition is gone can simply be made again. Your scans and choices are kept,
so making it again needs no new scan.

## FamilyCut Editions

- The picture is encoded again (on the CPU by default: about the original's size; or on the graphics card, about
  twice as fast and twice as big, in Settings). HDR movies stay HDR.
- The sound fades out and back in at every cut (unless you choose no fade), and stays exactly in step with the picture.
- Subtitles are moved to match the cuts; lines inside a cut are dropped. A line partly inside a cut stays, shown at
  the join for the time it has left, when at least 35% of it is left; with less, it is dropped. A line you flagged
  and chose to cut the scene for is always dropped once its cut reaches it, so its words are never read after the
  cut. The edition's log lists every line left out, and why.

## Plex or Jellyfin server

Optional. Plex often does not notice new files on a network drive until its next full library scan, which can be
hours away. If you give FamilyCut your Plex server's address and token (in **Settings > Libraries**, with a **Test**
button), then:

- after each new edition, FamilyCut asks your server to scan just that edition's folder, so it shows up within
  seconds;
- when it scans a movie, it reads the movie's cast list from your server, which helps the dialogue check tell who
  is talking to whom.

**Why a token?** Plex does not let any program ask your server for anything without one: the token is Plex's
password for apps, and it proves the request comes from you. FamilyCut uses it only to talk to your own server, in
the two ways above. It is never sent anywhere else (not even to plex.tv), never shown in a log, and kept only in
FamilyCut's settings on your PC. Leave the address and token empty and everything else works the same.

To find your token: in Plex Web, pick any movie, choose **...** > **Get Info** > **View XML**, and copy the text
after `X-Plex-Token=` at the end of the page's address. The address is your server's, like `192.168.1.20` (Plex's
usual port 32400 is added, or give your own after a colon: `192.168.1.20:32401`).

**Jellyfin** (new, not tested yet): choose **Jellyfin** as the media server (in **Settings > Libraries**) and give your
server's address and an API key, then press **Test**. After each new edition, FamilyCut tells Jellyfin about the new
file, so it scans just that folder, and its scans read the movie's cast from it. To make an API key: in Jellyfin, open **Dashboard > API Keys**, press
**+** and name it (for example "FamilyCut"). Like a Plex token, the key is used only with your own server, never written
to a log, and saved encrypted. The address is your server's, like `192.168.1.20` (Jellyfin's usual port 8096 is
added, or give your own after a colon); an `https://` address behind a web server is used as you type it.

## Notifications

Optional. FamilyCut can tell your phone when each scan or edition is done (or fails) and when the queue is finished,
so you know there are movies waiting for you to review. Choose which in **Settings > Notifications**. It uses
[ntfy](https://ntfy.sh), a free notification service you can also run yourself. If you set it up in ProfMute
first, FamilyCut starts with the same server and topic.

**Where to get it.** Install the free ntfy app (Android or iPhone), subscribe to a topic (any name you
make up), and type the same topic in **Settings > Notifications**. Press **Send a test** to check. The server is
`https://ntfy.sh` unless you run your own: give its address instead (`https://ntfy.example.com`, or
`http://192.168.1.30:8080` on your own network). For a server or topic that needs a login, fill in the user name and
password, or put an access token in the password box with no user name.

**What is sent.** Only a short message such as "Done: Iron Man (2008).mkv", to the server you named, and only
while a topic is filled in. Anyone who knows a topic on ntfy.sh can read it, so pick a long name nobody would guess,
or use your own server. The settings, password included, are kept only in FamilyCut's settings on your PC.

## What it connects to

FamilyCut has no account, no telemetry and no update check. It connects to these places, and no others:

- **GitHub and PyPI**, for Python and its libraries, the first time it is started after installing (by `uv`,
  which comes with it). When ffmpeg is missing, Windows' own `winget` installs it.
- **GitHub and Hugging Face**, for llama.cpp and the Gemma 4 AI model, the first time you scan a movie.
- **Your own Plex or Jellyfin server and an ntfy server**, only if you set them. The Plex token or Jellyfin API key
  is only ever sent to the server you typed in, and the ntfy login only to the ntfy server you typed in.

**Downloads are checked.** Every AI file is fixed to one exact version and has its SHA-256 checksum in
[downloads.py](downloads.py); every Python package has its checksum in [uv.lock](uv.lock). A file that does not match
is deleted and not used. Files already on your PC are checked the same way before they are used.

**Logins are encrypted.** The Plex token, the Jellyfin API key and your ntfy topic, user name and password are saved in
`familycut_settings.json`, in FamilyCut's folder, encrypted by Windows for your Windows account on this PC (Windows'
Data Protection API). On another PC or in another account the file is of no use: there you type them in again. The
three programs can read each other's, so you only type them in once.

## Building from source

You need [uv](https://docs.astral.sh/uv/) and Windows. To run from a clone of this repository:

```
uv sync
uv run python familycut_home.py
```

The installer is built by `build_dist.py`, which also needs [Inno Setup 6](https://jrsoftware.org/isinfo.php)
(`winget install --id JRSoftware.InnoSetup -e`) and the installers of the two sister programs, built first in
folders next to this one (SubSync first, then ProfMute, whose installer carries SubSync too):

```
uv run python build_dist.py
```

It compiles the small launcher (`launcher\FamilyCut.cs`), copies an explicit list of files into `dist\FamilyCut`,
checks that nothing personal went in, and builds `dist\FamilyCut-Setup-<version>.exe` with ProfMute's and SubSync's
installers inside (`installer\FamilyCut.iss`).

## Uninstalling

Your scans, choices and settings are kept unless you tick "Also remove my scans, choices and settings". If
FamilyCut installed ProfMute, you can tick "Also remove ProfMute" (it is unticked, because ProfMute also works on its
own); "Also remove SubSync" likewise. Your FamilyCut Editions and ProfMute Editions are never removed.

## License

MIT, see [LICENSE](LICENSE). FamilyCut uses other open source software and models, listed in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
