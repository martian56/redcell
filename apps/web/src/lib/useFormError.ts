import { useRef, useState } from 'react';

export function useFormError() {
  const opened = useRef(0);
  const [error, setError] = useState<string | null>(null);

  const startForm = () => {
    opened.current += 1;
    setError(null);
  };

  const startSubmit = () => {
    const mine = opened.current;
    setError(null);
    return () => opened.current === mine;
  };

  return { error, setError, startForm, startSubmit };
}
