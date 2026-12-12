import { zodResolver } from '@hookform/resolvers/zod';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link, useSearchParams } from 'react-router';
import { z } from 'zod';

import { errorMessage } from '../../components/layout/states';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Input } from '../../components/ui/input';
import { enterDemo, login } from '../../lib/api/client';
import { ApiError } from '../../lib/api/errors';
import { useAuthConfig } from '../../lib/queries/core';
import { AuthLayout } from './AuthLayout';

const schema = z.object({
  email: z.email('Enter a valid email address'),
  password: z.string().min(1, 'Enter your password'),
});
type Values = z.infer<typeof schema>;

export function authErrorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.code === 'AUTH_INVALID_CREDENTIALS') return 'That email and password don’t match.';
    if (e.code === 'AUTH_INACTIVE_USER') return 'This account is deactivated.';
    if (e.code === 'AUTH_EMAIL_EXISTS') return 'An account with this email already exists.';
    if (e.code === 'AUTH_REGISTRATION_CLOSED') return 'Sign-up is closed on this deployment.';
  }
  return errorMessage(e);
}

/** "Enter demo": one shared, seeded account whose data is simulated or replayed, never real. */
function EnterDemo() {
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const onEnter = async () => {
    setBusy(true);
    setFailure(null);
    try {
      await enterDemo();
    } catch (e) {
      setFailure(errorMessage(e));
      setBusy(false);
    }
  };
  return (
    <section aria-labelledby="demo-h" className="mt-8 border-t border-hairline pt-6">
      <h2 id="demo-h" className="text-h3 font-semibold">
        Just looking?
      </h2>
      <p className="mt-1 text-body-sm text-ink-muted">
        Explore a shared demo account. Its transactions are simulated or replayed from held-out
        public datasets, not anyone’s real money.
      </p>
      <Button className="mt-4 w-full" size="lg" loading={busy} onClick={() => void onEnter()}>
        Enter demo
      </Button>
      {failure ? (
        <p role="alert" className="mt-3 text-body-sm text-expense">
          {failure}
        </p>
      ) : null}
    </section>
  );
}

export default function LoginPage() {
  const [params] = useSearchParams();
  const config = useAuthConfig();
  const { register, handleSubmit, formState, setError } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: '', password: '' },
  });

  // On success the session flips to authenticated and <GuestOnly> redirects to ?next= (or /).
  const onSubmit = handleSubmit(async (v) => {
    try {
      await login(v.email, v.password);
    } catch (e) {
      setError('root', { message: authErrorMessage(e) });
    }
  });

  const next = params.get('next');
  return (
    <AuthLayout title="Welcome back" subtitle="Sign in to see your money as it stands today.">
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
        <Field label="Email" error={formState.errors.email?.message}>
          <Input type="email" autoComplete="email" {...register('email')} autoFocus />
        </Field>
        <Field label="Password" error={formState.errors.password?.message}>
          <Input type="password" autoComplete="current-password" {...register('password')} />
        </Field>
        {formState.errors.root?.message ? (
          <p
            role="alert"
            className="rounded-sm bg-expense-soft px-3 py-2 text-body-sm text-expense"
          >
            {formState.errors.root.message}
          </p>
        ) : null}
        <Button type="submit" variant="primary" size="lg" loading={formState.isSubmitting}>
          Sign in
        </Button>
      </form>
      {config.data?.registration_enabled ? (
        <p className="mt-6 text-body-sm text-ink-muted">
          New to Lumen?{' '}
          <Link
            to={next ? `/register?next=${encodeURIComponent(next)}` : '/register'}
            className="font-medium text-accent-text underline underline-offset-4"
          >
            Create an account
          </Link>
        </p>
      ) : null}
      {config.data?.demo_enabled ? <EnterDemo /> : null}
    </AuthLayout>
  );
}
