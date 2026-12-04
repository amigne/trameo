/** The name `{{author}}` gives in templates (#19): the account using this device. */
let author = "";

export function setTemplateAuthor(name: string): void {
  author = name;
}

export function templateAuthor(): string {
  return author;
}
