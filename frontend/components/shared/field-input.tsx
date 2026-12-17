import { Input } from "@/components/ui/input"
import { errorProps } from "@/lib/shared/field-errors"

/** What is wrong with a field, under it. */
export function FieldError({ id, message }: { id: string; message?: string }) {
  return message ? (
    <p id={`${id}-problem`} className="text-sm text-destructive">
      {message}
    </p>
  ) : null
}

/** A movement form's input with its error: what the form found missing on
 * submitting, or what the server refused in it. */
export function FieldInput({
  form,
  id,
  "aria-describedby": help,
  ...props
}: Omit<React.ComponentProps<typeof Input>, "form"> & {
  id: string
  form: { problem: (id: string) => string | undefined }
}) {
  const message = form.problem(id)
  return (
    <>
      <Input
        id={id}
        {...props}
        {...errorProps(!!message, `${id}-problem`, help)}
      />
      <FieldError id={id} message={message} />
    </>
  )
}
