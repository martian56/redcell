import { useEffect, useRef, useState } from 'react';

export function useFormError() {
  const opened = useRef(0);
  const hidden = useRef(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    hidden.current = false;
    return () => {
      hidden.current = true;
    };
  }, []);

  const startForm = () => {
    opened.current += 1;
    hidden.current = false;
    setError(null);
  };

  const closeForm = () => {
    hidden.current = true;
  };

  const startSubmit = () => {
    const mine = opened.current;
    setError(null);
    const isLatest = () => opened.current === mine;
    return { isLatest, isShown: () => isLatest() && !hidden.current };
  };

  return { error, setError, startForm, closeForm, startSubmit };
}
