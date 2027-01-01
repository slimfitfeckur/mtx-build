"""Adds two 'Find delay and speed' entries (fit audio, or fit video) and a subtitle sync entry to the track right-click menu. Usage: patch.py <mkvtoolnix source folder>"""
import pathlib, sys
f = pathlib.Path(sys.argv[1], "src/mkvtoolnix-gui/merge/input.cpp")
s = f.read_text(encoding="utf-8")
old = "  p.tracksMenu->exec(p.ui->tracks->viewport()->mapToGlobal(pos));\n"
new = r'''  auto selected = selectedTracks();
  Track *audio  = (selected.size() == 1) && selected[0]->isAudio() ? selected[0] : nullptr;
  Track *subtitle = (selected.size() == 1) && selected[0]->isSubtitles() ? selected[0] : nullptr;
  Track *video  = nullptr;
  for (auto const &track : p.config.m_tracks)
    if (track->m_type == TrackType::Video) { video = track; break; }

  auto fitAudioAction = p.tracksMenu->addAction(u"Find delay and speed: fit audio to video"_s);
  auto fitVideoAction = p.tracksMenu->addAction(u"Find delay and speed: fit video to audio"_s);
  auto subtitleAction = p.tracksMenu->addAction(u"Find delay and speed for this subtitle"_s);
  subtitleAction->setEnabled(subtitle && video);
  auto usable         = audio && video && (audio->m_file != video->m_file);
  fitAudioAction->setEnabled(usable);
  fitVideoAction->setEnabled(usable);
  auto chosen   = p.tracksMenu->exec(p.ui->tracks->viewport()->mapToGlobal(pos));
  auto fitVideo = chosen == fitVideoAction;
  auto fitSubtitle = chosen == subtitleAction;
  auto run      = fitVideo || fitSubtitle || (chosen == fitAudioAction);
  p.tracksMenu->removeAction(subtitleAction);
  delete subtitleAction;
  p.tracksMenu->removeAction(fitAudioAction);
  p.tracksMenu->removeAction(fitVideoAction);
  delete fitAudioAction;
  delete fitVideoAction;
  if (!run)
    return;

  // From here on "audio" is the track being synced, which may be a subtitle.
  if (fitSubtitle)
    audio = subtitle;

  // FFmpeg numbers the streams of each type 0, 1, 2 within each file.
  auto audioIndex = [](Track *wanted) {
    int index = 0;
    for (auto const &track : wanted->m_file->m_tracks) {
      if (track.get() == wanted)
        break;
      if (track->m_type == wanted->m_type)
        ++index;
    }
    return index;
  };

  auto process = new QProcess{this};
  auto done    = [this, process, audio, video, fitVideo, fitSubtitle](bool ok) {
    auto &d     = *p_func();
    auto output = QString::fromUtf8(process->readAllStandardOutput()).trimmed().split(u' ');
    auto error  = QString::fromUtf8(process->readAllStandardError()).right(800);
    process->deleteLater();

    if (!ok || (output.size() != 3) || !d.config.m_tracks.contains(audio)) {
      Util::MessageBox::warning(this)->title(u"Auto sync"_s).text(u"Auto sync failed. "_s + error.toHtmlEscaped()).exec();
      return;
    }

    auto stretch   = output[1] == u"-"_s ? QString{} : output[1];


    if (!d.config.m_tracks.contains(video)) {
      Util::MessageBox::warning(this)->title(u"Auto sync"_s).text(u"The video track was removed."_s).exec();
      return;
    }

    // Fitting the video: the new audio keeps its speed, the video file's tracks are retimed by the inverse.
    auto newDelay     = output[0];
    auto newStretch   = stretch;
    auto videoStretch = QString{};

    if (fitVideo) {
      auto factor = 1.0;
      auto parts  = stretch.split(u'/');
      if (parts.size() == 2) {
        factor       = parts[1].toDouble() / parts[0].toDouble();
        videoStretch = parts[1] + u"/"_s + parts[0];
      }
      newDelay   = QString::number(qRound(output[0].toDouble() * factor));
      newStretch = QString{};
    }

    // The new audio, plus subtitles and chapters from any file other than the video's.
    QList<Track *> newTracks, videoTracks;
    for (auto const &track : d.config.m_tracks) {
      auto timed = track->isSubtitles() || (track->m_type == TrackType::Chapters);
      if (fitSubtitle) {
        // Only the chosen subtitle, plus its neighbours if it comes from a separate file.
        if ((track == audio) || (track->isSubtitles() && (track->m_file == audio->m_file) && (audio->m_file != video->m_file)))
          newTracks << track;
        continue;
      }
      if (track == audio)
        newTracks << track;
      else if (track->m_file == video->m_file) {
        if (fitVideo && (timed || track->isAudio() || (track->m_type == TrackType::Video)))
          videoTracks << track;
      } else if (timed)
        newTracks << track;
    }

    auto question = u"Delay: %1 ms<br>Stretch by: %2<br>Confidence: %3 (below 8 is doubtful)<br><br>"_s
                      .arg(newDelay).arg(newStretch.isEmpty() ? u"none"_s : newStretch).arg(output[2]);
    if (fitVideo)
      question += u"Video file stretched by: %1 (%2 track(s) and chapter entries)<br>"_s
                    .arg(videoStretch.isEmpty() ? u"none"_s : videoStretch).arg(videoTracks.size());
    if (fitSubtitle)
      question += u"Apply to %1 subtitle track(s)?"_s.arg(newTracks.size());
    else
      question += u"Apply the delay to %1 item(s): the new audio, and subtitles and chapters not from the video file?"_s.arg(newTracks.size());

    auto answer = Util::MessageBox::question(this)->title(u"Auto sync"_s).text(question).exec();
    if ((answer != QMessageBox::Yes) || !d.config.m_tracks.contains(audio))
      return;

    // The question box runs an event loop, so tracks may have been removed meanwhile.
    for (auto const &track : newTracks)
      if (d.config.m_tracks.contains(track)) {
        track->m_delay     = newDelay;
        track->m_stretchBy = newStretch;
      }
    for (auto const &track : videoTracks)
      if (d.config.m_tracks.contains(track)) {
        track->m_delay     = QString{};
        track->m_stretchBy = videoStretch;
      }

    auto now = selectedTracks();
    if ((now.size() == 1) && (newTracks.contains(now[0]) || videoTracks.contains(now[0])) && d.config.m_tracks.contains(now[0])) {
      d.ui->delay->setText(now[0]->m_delay);
      d.ui->stretchBy->setText(now[0]->m_stretchBy);
    }
  };

  connect(process, &QProcess::finished, this, [done](int code, QProcess::ExitStatus status) {
    done((status == QProcess::NormalExit) && (code == 0));
  });
  connect(process, &QProcess::errorOccurred, this, [done](QProcess::ProcessError e) {
    if (e == QProcess::FailedToStart)
      done(false);
  });

  process->start(u"py"_s, { App::applicationDirPath() + u"/autosync.py"_s,
                            video->m_file->m_fileName, u"0"_s,
                            audio->m_file->m_fileName, (fitSubtitle ? u"s"_s : QString{}) + QString::number(audioIndex(audio)) });
'''
assert s.count(old) == 1, "This source version differs; patch not applied."
s = s.replace(old, new).replace("#include <QFileInfo>\n", "#include <QFileInfo>\n#include <QProcess>\n")
f.write_text(s, encoding="utf-8")
print("Patched", f)
