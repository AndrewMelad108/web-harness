import { useState } from 'react';
import type { FormEvent } from 'react';
import { t } from './i18n/t';
import { addNote, removeNote, sortNotes } from './notes/notes';
import type { Note } from './notes/notes';

export function App() {
  const [notes, setNotes] = useState<Note[]>([]);
  const [draft, setDraft] = useState('');

  const add = (event: FormEvent) => {
    event.preventDefault();
    setNotes(addNote(notes, draft, Date.now()));
    setDraft('');
  };

  return (
    <main>
      <h1>{t('notes.title')}</h1>
      <form className="row" onSubmit={add}>
        <input
          aria-label={t('notes.placeholder')}
          placeholder={t('notes.placeholder')}
          value={draft}
          onChange={event => setDraft(event.target.value)}
        />
        <button type="submit">{t('notes.add')}</button>
      </form>
      {notes.length === 0 ? (
        <p>{t('notes.empty')}</p>
      ) : (
        <ul>
          {sortNotes(notes).map(note => (
            <li className="row" key={note.id}>
              <span>{note.text}</span>
              <button
                type="button"
                onClick={() => setNotes(removeNote(notes, note.id))}
              >
                {t('notes.delete')}
              </button>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
