import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link } from 'react-router';
import { z } from 'zod';

import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Input } from '../../components/ui/input';
import { register as registerAccount } from '../../lib/api/client';
import { useAuthConfig } from '../../lib/queries/core';
import { AuthLayout } from './AuthLayout';
import { authErrorMessage } from './LoginPage';

// Mirrors RegisterRequest: email, password 8–128, optional full_name ≤ 200.
const schema = z.object({
  fullName: z.string().trim().max(200, 'Keep it under 200 characters'),
  email: z.email('Enter a valid email address'),
  password: z.string().min(8, 'Use at least 8 characters').max(128, 'Use at most 128 characters'),
});
type Values = z.infer<typeof schema>;

function RegistrationClosed() {
  return (
    <AuthLayout title="Sign-up is closed" subtitle="This deployment runs a single demo account.">
      <p className="text-body text-ink-muted">
        New accounts can’t be created here. You can explore the shared demo from the sign-in page.
      </p>
      <Link
        to="/login"
        className="mt-6 inline-block font-medium text-accent-text underline underline-offset-4"
      >
        Go to sign in
      </Link>
    </AuthLayout>
  );
}

export default function RegisterPage() {
  const config = useAuthConfig();
  if (config.data && !config.data.registration_enabled) return <RegistrationClosed />;
  return <RegisterForm />;
}

function RegisterForm() {
  const { register, handleSubmit, formState, setError } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { fullName: '', email: '', password: '' },
  });

  const onSubmit = handleSubmit(async (v) => {
    try {
      await registerAccount(v.email, v.password, v.fullName || undefined);
    } catch (e) {
      setError('root', { message: authErrorMessage(e) });
    }
  });

  return (
    <AuthLayout
      title="Create your account"
      subtitle="Two minutes to set up. Start with one wallet."
    >
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
        <Field
          label="Name"
          hint="Optional — used to greet you"
          error={formState.errors.fullName?.message}
        >
          <Input autoComplete="name" {...register('fullName')} autoFocus />
        </Field>
        <Field label="Email" error={formState.errors.email?.message}>
          <Input type="email" autoComplete="email" {...register('email')} />
        </Field>
        <Field
          label="Password"
          hint="At least 8 characters"
          error={formState.errors.password?.message}
        >
          <Input type="password" autoComplete="new-password" {...register('password')} />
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
          Create account
        </Button>
      </form>
      <p className="mt-6 text-body-sm text-ink-muted">
        Already have an account?{' '}
        <Link to="/login" className="font-medium text-accent-text underline underline-offset-4">
          Sign in
        </Link>
      </p>
    </AuthLayout>
  );
}
