import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, test } from 'vitest';
import { App } from '../src/App';

afterEach(cleanup);

test('adds a note and deletes it', () => {
  render(<App />);
  expect(screen.getByText('No notes yet')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Write a note'), {
    target: { value: 'Buy milk' },
  });
  fireEvent.click(screen.getByText('Add'));
  expect(screen.getByText('Buy milk')).toBeTruthy();
  fireEvent.click(screen.getByText('Delete'));
  expect(screen.queryByText('Buy milk')).toBeNull();
});
