import { useEffect, useState } from 'react';
import { getApiHeaders } from '../utils/session';
import './DilemmaVoteList.css';

const API_URL = import.meta.env.VITE_API_URL;

// Below this many votes a percentage says more about luck than about people.
const MIN_VOTES = 100;
const DIMENSIONS = ['Empathy', 'Integrity', 'Responsibility', 'Justice', 'Altruism', 'Honesty'];

const COPY = {
  en: {
    votes: (count) => `${count.toLocaleString('en')} votes`,
    even: 'Almost an even split',
    majority: 'Divided, with a majority',
    clear: 'A clear majority',
  },
  it: {
    votes: (count) => `${count.toLocaleString('it')} voti`,
    even: 'Quasi metà e metà',
    majority: 'Divisi, con una maggioranza',
    clear: 'Una maggioranza netta',
  },
};

const fetchByBaseId = async (ids, language, signal) => {
  const response = await fetch(
    `${API_URL}/dilemmas/by-ids?ids=${encodeURIComponent(ids.join(','))}&language=${language}`,
    { headers: getApiHeaders(), signal },
  );
  if (!response.ok) throw new Error(`dilemmas fetch failed: ${response.status}`);
  const { dilemmas } = await response.json();
  return Object.fromEntries((dilemmas || []).map((item) => [item._id.replace(/-[a-z]+$/, ''), item]));
};

// The same dilemma in two languages can be added up only if its answers are in
// the same order: the six values of each answer do not depend on the language.
const sameAnswerOrder = (a, b) => ['first', 'second'].every((answer) => DIMENSIONS.every((dimension) => {
  const key = `${answer}Answer${dimension}`;
  return a[key] !== undefined && a[key] === b[key];
}));

const splitOf = (item, otherLanguage) => {
  let first = item.yesCount || 0;
  let second = item.noCount || 0;
  if (otherLanguage && sameAnswerOrder(item, otherLanguage)) {
    first += otherLanguage.yesCount || 0;
    second += otherLanguage.noCount || 0;
  }
  const total = first + second;
  if (total < MIN_VOTES) return null;
  const firstPct = Math.round((first / total) * 100);
  return { total, firstPct, secondPct: 100 - firstPct };
};

const verdictKey = ({ firstPct, secondPct }) => {
  const top = Math.max(firstPct, secondPct);
  if (top <= 55) return 'even';
  return top >= 80 ? 'clear' : 'majority';
};

/**
 * TASK-408: a list of dilemmas with the way players split. Text and
 * percentages of an item always come from the same API reply; until it arrives,
 * or if it fails, the item shows its packaged text and no percentage.
 */
export default function DilemmaVoteList({ items, locale }) {
  const [live, setLive] = useState({ items, own: {}, other: {} });
  const copy = COPY[locale];

  useEffect(() => {
    const controller = new AbortController();
    const ids = items.map((item) => item.id);
    // Few people play in Italian: the Italian page adds the English votes.
    Promise.all([
      fetchByBaseId(ids, locale, controller.signal),
      locale === 'it' ? fetchByBaseId(ids, 'en', controller.signal) : {},
    ])
      .then(([own, other]) => setLive({ items, own, other }))
      .catch((error) => {
        if (error.name !== 'AbortError') console.error('Error fetching dilemma votes:', error);
      });
    return () => controller.abort();
  }, [items, locale]);

  return (
    <ol className="dilemma-vote-list">
      {items.map((item) => {
        const own = live.items === items ? live.own[item.id] : undefined;
        const text = own || item;
        const split = own ? splitOf(own, live.other[item.id]) : null;
        const answers = [
          { key: 'a', text: text.firstAnswer, pct: split?.firstPct },
          { key: 'b', text: text.secondAnswer, pct: split?.secondPct },
        ];
        return (
          <li key={item.id}>
            <h3>{item.title}</h3>
            <p>{text.dilemma}</p>
            <ul className="dilemma-vote-answers">
              {answers.map((answer) => (
                <li key={answer.key} className={`dilemma-vote-answer dilemma-vote-answer-${answer.key}`}>
                  {split && <span className="dilemma-vote-bar" style={{ width: `${answer.pct}%` }} aria-hidden="true" />}
                  <span className="dilemma-vote-text">{answer.text}</span>
                  {split && <strong>{answer.pct}%</strong>}
                </li>
              ))}
            </ul>
            {split && (
              <p className="dilemma-vote-summary">{copy[verdictKey(split)]} · {copy.votes(split.total)}</p>
            )}
            <p className="dilemma-vote-comment">{item.comment}</p>
          </li>
        );
      })}
    </ol>
  );
}
