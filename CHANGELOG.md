# Changelog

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
