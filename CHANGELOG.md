# Changelog

## 1.0.5 - 2026-12-30

- Comes with ProfMute 2.0.5, which fixes **FamilyCut Editions that would not play on some devices.** In an edition
  where nothing is cut and only the language is cleaned (ProfMute writes those), the sound was stored in the file
  minutes away from the picture it goes with. Most players cope, but a device that has Plex convert the video as it
  plays (a web browser, for example) stalled after a few seconds. Editions with scenes cut were not affected. A
  language-only edition made before keeps the problem until it is made again (minutes, as nothing is cut).

## 1.0.4 - 2026-12-30

- Comes with ProfMute 2.0.4, which needs far less memory to speak a clean word, and so no longer crashes so easily with
  other programs open.
- **Double-click a job in the queue to see its own messages**, and why it failed, in a window of its own. It follows
  a job that is still running, and remembers its size and place.
- **The messages stay where you scroll them.** Scrolled up to read something, they no longer jump back to the bottom
  with every new line; scroll back down and they follow again.
- **A crash says so.** With the PC short of memory, a job could end without a word about why.
  Now the queue and the messages say that it crashed, how little memory was free, and where it was.

## 1.0.3 - 2026-12-26

- **Scan the dialogue only**, a new button next to Scan, for a movie you know has no scenes to cut: the AI reads the
  subtitles and does not look at the pictures, so it takes minutes instead of an hour. The movie's status says "(dialogue
  only)", so it never looks as if its pictures were checked. Scenes and choices from an earlier scan are kept, and a
  whole scan later on keeps the choices made here. It needs English subtitles; without them, ProfMute's new FamilyCut
  check can go by what it hears, but misses far more that way.
- **The Show filter works for TV shows too.** It was greyed out there. Now it lists only the shows and seasons with an episode that fits, with only those episodes in them, and picking a show or a season picks only those (the first time, it takes a moment to read every episode).
- **No more missing episodes in the clean library.** With nothing cut and nothing to clean in the language, Make said
  there was nothing to make, so the episode was not there when you watched the show from the clean library. Now it is
  copied as a FamilyCut Edition with nothing changed (minutes: nothing is encoded again), with the subtitles next to
  it. The new box **Make an edition even when nothing needs changing** under the Make button (on by default) turns it
  off. A movie whose language ProfMute checked and found nothing to clean in, with nothing cut, could not be made at
  all ("ProfMute could not write the FamilyCut Edition"); now it is copied too. And Make's message about a whole show
  lists the first few episodes and how many more, instead of running off the screen.
- A part of the dialogue the AI gave no usable answer about was passed over without a word. Now it is asked again in
  smaller pieces, and if there is still no answer the scan says so instead of finishing.
- When a movie's subtitle file was replaced by another one, scanning again kept the lines flagged in the old file. Now
  the new one is read.
- Comes with ProfMute 2.0.3, where the same check can be run on a movie while its language is cleaned.

## 1.0.2 - 2026-12-15

- **Bigger Windows text and small screens** ([issue #1](https://github.com/SevynTech/FamilyCut/issues/1)). With
  Windows' Scale set to 125 % or more, or on a laptop screen, parts of the windows were cut off; in the review screen
  the choices (Cut the scene, Replace a word, Mute a word, Leave it in) could not be seen at all. Now each window opens
  no bigger than the screen it is on. The review screen fits itself to the room there is: the player gets smaller,
  the scene and your choice stay beside it (or go under it when there is no room), rows of buttons wrap, and what
  still does not fit can be scrolled to. Next scene and Done always stay in view. The start screen's right side and
  Settings do the same, and Settings keeps Save and Cancel in view.
- **The clean subtitles of an edition where nothing is cut**
  ([issue #2](https://github.com/SevynTech/FamilyCut/issues/2)). When only the language was cleaned, the cleaned
  subtitles stayed in FamilyCut's work folder, so the FamilyCut Edition had none next to it, and the movie's own
  English subtitle tracks inside it still showed the words. Now `<edition>.en.srt` is written next to it, and the
  English subtitle tracks inside the movie are left out of it (other languages stay). Forced English subtitles (the
  lines shown for scenes in another language) are kept when they are text, with each swear replaced by a clean word
  so the line still makes sense ("Get the hell out" -> "Get the heck out"). An edition made
  before: make it again (minutes, as nothing is cut).
- In an edition with scenes cut, the clean subtitles are no longer moved twice when the subtitle file was out of step
  with the sound.
- **What ProfMute muted can be looked over** for FamilyCut's movies: Review... in ProfMute's window for FamilyCut
  lists every word muted or said differently in the FamilyCut Edition, and every one left in, with why. Hear each spot
  in the FamilyCut Edition (a spot in a scene cut out is marked) or in the original.
- Comes with ProfMute 2.0.2 and SubSync 1.0.2.

## 1.0.1 - 2026-12-12

A security update. Thank you to MrLeavingCursed on Reddit, who looked through the code and pointed out that downloads
were not checked; all three programs were then gone through.

- **Every AI file is checked before it is used.** Each download is fixed to one exact version, over https only, and
  its SHA-256 checksum must match the one in the program (`downloads.py`); a file that does not match is deleted and
  not used. What is already on your PC is checked once and not downloaded again.
- **llama.cpp's zip files** are checked before they are opened, and only the files on FamilyCut's own list are taken
  out of them, each one checked as well.
- **A results file can no longer say which program is run.** A movie's results hold the command that has ProfMute
  write the clean sound. FamilyCut now always runs the ProfMute on this PC, with this movie, only with ProfMute's own
  options, and only writing in FamilyCut's work folder. Results files lying next to a movie (which could have come
  with it) are not used any more; FamilyCut's own have always been in its work folder.
- **The Plex token and the ntfy login are saved encrypted**, by Windows itself, for your Windows account only. They
  were in plain text in the settings file before; what you had saved is encrypted when you update, and you don't have
  to type anything in again.
- **The Plex token and the ntfy login** never leave the server you typed in: an answer that sends on to another
  address is refused, with a message that says which address.
- The local AI server FamilyCut starts while it works now needs a key that is made new each time, so no other program
  or web page on the PC can use it.
- Programs such as ffmpeg are only started from where they are installed, never from the folder a movie is in, and the
  sister programs are only looked for where their installers put them or next to this program's folder.
- **Uninstalling with "Also remove my scans, choices and settings"** removes only FamilyCut's own files. Before, it
  removed the whole folder FamilyCut was installed in, with anything else you had put there.
- The player opens only files on this PC, and starts no add-on scripts.
- Pillow, the library that opens the pictures, is updated to 13.0.0, which fixes known security problems.
- Comes with ProfMute 2.0.1 and SubSync 1.0.1. The README now lists everything FamilyCut connects to.

## 1.0.0 - 2026-12-12

The first release.

- **Start screen** with your Plex movie and TV libraries, what has been done to each movie, whether it already has
  a FamilyCut Edition or a ProfMute Edition, and a queue that scans and makes FamilyCut Editions one after another (and can shut the PC down when it is done). Batches: show only the
  movies not scanned, to review or ready to make, and pick them all with Ctrl+A; a TV show or season counts as all
  its episodes. Movies outside your libraries can be added with Add files... and Add folder....
- **Scan**: a local AI (Gemma 4 12B with vision) looks at a picture every 3 seconds and takes a closer look at
  anything it is unsure about; it reads the subtitles for sexual talk and for dialogue about same-sex
  relationships and sexual orientation, with the cast from
  Plex. A stopped scan goes on where it stopped.
- **Review screen**: every flag with pictures, the lines spoken and a built-in player; cuts snap to shot changes,
  with a sound fade of your choice and a preview of the cut. Where flags overlap, the part another flag cuts is
  striped on the bar, with a note; a scene left in is grey, and two cuts less than 5 seconds apart can be joined
  into one (**Join with that cut**). Ctrl- or Shift-click several flags to see all their cuts on the bar at once. **Done: back to the movie list** to review the next movie, or **Done: make the
  FamilyCut Edition**.
- **Clean the language** with ProfMute's own review, in the open; ProfMute comes with FamilyCut. Pick several
  movies on the start screen and ProfMute takes them as one batch: it listens to each, asks its questions together
  and shows each transcript, and each movie is done in FamilyCut as soon as its transcript is checked. When you cut
  nothing but cleaned the language, it is still a FamilyCut Edition: ProfMute writes it with the picture copied as
  it is, so it takes minutes instead of a long encode.
- **FamilyCut Editions** as Plex editions, with subtitles that follow the cuts; HDR stays HDR; CPU or graphics card.
  A subtitle line partly inside a cut stays at the join when at least 35% of it is left; the line a scene was cut
  for never stays. An edition is put in place only once it is complete (it is made as `<edition>.mkv.part`
  first), so a stopped or failed make leaves no broken edition for Plex to list.
- **What to flag** (Settings): sex scenes and nudity always; everything else is a choice, and every choice about
  couples is the same for a man and a woman as for two men or two women (any kiss, or only a passionate or long
  one). Also: dialogue about a same-sex relationship or sexual orientation, sexual talk whoever it is about, and
  provocative dancing or posing. All of them are on to start with.
- **Remembers its windows**: the start screen opens where you left it, at the size you left it (or maximized); the
  review window likewise.
- **Messages pane** below the list, as ProfMute has: what each scan and edition is doing, with a divider you can
  drag. The start screen now looks like ProfMute's (the same text size, row spacing, buttons and check boxes).
- **Notifications on your phone** through ntfy (ntfy.sh or your own server; **Settings > Notifications**): when each
  scan or edition is done or fails, and when the queue is done. Off until you fill in a topic; the server and topic
  set in ProfMute are used to start with.
- **Forget the scan** on the start screen, for a movie you don't want an edition of: its flags, choices and
  language check are deleted and it shows as not scanned again. The movie and its editions are not touched. A scan
  stopped partway shows as "Scan stopped", and Forget deletes what it has done so far.
- **Mark as planned** on the start screen: a note for yourself on movies you mean to scan; **Show** "Planned" lists
  them. It does nothing else, and the mark goes once the movie is scanned.
- **Deleted editions are noticed**: the list looks for editions again when you switch back to it or press F5.
- **Plex**: tells your Plex server about each new edition (address and token in Settings).
- **SubSync comes with FamilyCut**: before a scan reads the subtitles, SubSync puts the subtitle file in step with
  the movie (early, late, or made for another cut of it), so the dialogue flags land on the right moments.
  **Settings > What to flag**, on to start with. FamilyCut keeps its own copy of the subtitles each scan read, so a
  subtitle file changed after the scan never moves its flags. A **SubSync** column on the start screen shows what
  SubSync last made of each movie's subtitles, whoever ran it.
- **An orange icon**, so FamilyCut is easy to tell apart from ProfMute (blue) and SubSync (teal) at a glance.
- **Dark title bars** on every FamilyCut window, as in ProfMute.
- **No sound fade** at a cut, if you choose: **None** in the sound fade box (the sound then cuts with the picture).
- **Flags of your own** in the review screen: **Add a cut...** anywhere (as many as you need), and **Change a
  word in the picked line** on any line under "What was said" (so a scene can be cut and a word just after it
  replaced). They are kept when the movie is scanned again; **Remove this flag** takes one away.
- **Stop the running job** asks whether to stop just that job or the whole queue (the same in ProfMute and
  SubSync).
- **Shut down the PC when the queue is done** works with Clean the language: tick it in ProfMute's window, and once
  every movie is listened to ProfMute closes, the queue runs, and the PC shuts down. At the next start FamilyCut
  reminds you of the movies whose language is not checked yet (**Carry on now**, **Remind me next time**, **Don't
  remind me**); nothing heard or answered is lost either way. The box explains it all when the mouse rests on it.
