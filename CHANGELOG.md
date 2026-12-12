# Changelog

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
