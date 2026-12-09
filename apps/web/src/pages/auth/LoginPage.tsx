import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link, useSearchParams } from 'react-router';
import { z } from 'zod';

import { errorMessage } from '../../components/layout/states';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Input } from '../../components/ui/input';
import { login } from '../../lib/api/client';
import { ApiError } from '../../lib/api/errors';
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
  }
  return errorMessage(e);
}

export default function LoginPage() {
  const [params] = useSearchParams();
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
      <p className="mt-6 text-body-sm text-ink-muted">
        New to Lumen?{' '}
        <Link
          to={next ? `/register?next=${encodeURIComponent(next)}` : '/register'}
          className="font-medium text-accent-text underline underline-offset-4"
        >
          Create an account
        </Link>
      </p>
    </AuthLayout>
  );
}
