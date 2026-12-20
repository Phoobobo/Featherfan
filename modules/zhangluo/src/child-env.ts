const STRIPPED_CHILD_ENV_KEYS = [
  'FEATHERFAN_BRIDGE_TOKEN',
  'SUPERBOT_TOKEN',
  'SUPERBOT_BOT_TOKEN',
] as const

export function sanitizedChildEnv(base: NodeJS.ProcessEnv = process.env): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = { ...base }
  for (const key of STRIPPED_CHILD_ENV_KEYS) {
    delete env[key]
  }
  return env
}
