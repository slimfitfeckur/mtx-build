"""Adds 'Find delay and speed' to the track right-click menu. Usage: patch.py <mkvtoolnix source folder>"""
import pathlib, sys
f = pathlib.Path(sys.argv[1], "src/mkvtoolnix-gui/merge/input.cpp")
s = f.read_text(encoding="utf-8")
old = "  p.tracksMenu->exec(p.ui->tracks->viewport()->mapToGlobal(pos));\n"
new = r'''  auto selected = selectedTracks();
  Track *audio  = (selected.size() == 1) && selected[0]->isAudio() ? selected[0] : nullptr;
  Track *video  = nullptr;
  for (auto const &track : p.config.m_tracks)
    if (track->m_type == TrackType::Video) { video = track; break; }

  auto action = p.tracksMenu->addAction(u"Find delay and speed (FFmpeg)"_s);
  action->setEnabled(audio && video && (audio->m_file != video->m_file));
  auto chosen = p.tracksMenu->exec(p.ui->tracks->viewport()->mapToGlobal(pos));
  auto run    = chosen == action;
  p.tracksMenu->removeAction(action);
  delete action;
  if (!run)
    return;

  // FFmpeg numbers audio streams 0, 1, 2 within each file.
  auto audioIndex = [](Track *wanted) {
    int index = 0;
    for (auto const &track : wanted->m_file->m_tracks) {
      if (track.get() == wanted)
        break;
      if (track->isAudio())
        ++index;
    }
    return index;
  };

  auto process = new QProcess{this};
  auto done    = [this, process, audio](bool ok) {
    auto &d     = *p_func();
    auto output = QString::fromUtf8(process->readAllStandardOutput()).trimmed().split(u' ');
    auto error  = QString::fromUtf8(process->readAllStandardError()).right(800);
    process->deleteLater();

    if (!ok || (output.size() != 3) || !d.config.m_tracks.contains(audio)) {
      Util::MessageBox::warning(this)->title(u"Auto sync"_s).text(u"Auto sync failed. "_s + error.toHtmlEscaped()).exec();
      return;
    }

    auto stretch   = output[1] == u"-"_s ? QString{} : output[1];

    // Subtitles from the same file as the audio share its timing.
    QList<Track *> targets{audio};
    for (auto const &track : d.config.m_tracks)
      if ((track->m_file == audio->m_file) && track->isSubtitles())
        targets << track;

    auto question  = u"Delay: %1 ms<br>Stretch by: %2<br>Confidence: %3 (below 8 is doubtful)<br><br>Apply to the audio track and %4 subtitle track(s) from the same file?"_s
                       .arg(output[0]).arg(stretch.isEmpty() ? u"none"_s : stretch).arg(output[2]).arg(targets.size() - 1);
    auto answer    = Util::MessageBox::question(this)->title(u"Auto sync"_s).text(question).exec();
    if ((answer != QMessageBox::Yes) || !d.config.m_tracks.contains(audio))
      return;

    // The question box runs an event loop, so tracks may have been removed meanwhile.
    for (auto const &track : targets)
      if (d.config.m_tracks.contains(track)) {
        track->m_delay     = output[0];
        track->m_stretchBy = stretch;
      }

    auto now = selectedTracks();
    if ((now.size() == 1) && targets.contains(now[0]) && d.config.m_tracks.contains(now[0])) {
      d.ui->delay->setText(output[0]);
      d.ui->stretchBy->setText(stretch);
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
                            audio->m_file->m_fileName, QString::number(audioIndex(audio)) });
'''
assert s.count(old) == 1, "This source version differs; patch not applied."
s = s.replace(old, new).replace("#include <QFileInfo>\n", "#include <QFileInfo>\n#include <QProcess>\n")
f.write_text(s, encoding="utf-8")
print("Patched", f)
