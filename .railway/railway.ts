import { defineRailway, github, postgres, project, service, volume } from 'railway/iac';

export default defineRailway(ctx => {
  const source = github('parshav42/InterviewPrep', { branch: 'main' });
  const database = postgres('postgres');
  const modelFiles = volume('ollama-models', { sizeMB: 4096 });
  const uploads = volume('resume-uploads', { sizeMB: 2048 });
  const models = { PLAYBOOK_EMBED_MODEL: 'nomic-embed-text' };

  const ollama = service('ollama', {
    source,
    replicas: 1,
    volumeMounts: { '/models': modelFiles },
    env: { ...models, OLLAMA_MODEL: '', PORT: '11434', RAILWAY_DOCKERFILE_PATH: 'deploy/ollama/Dockerfile' },
  });

  const api = service('api', {
    source,
    healthcheck: '/health',
    replicas: 1,
    volumeMounts: { '/data': uploads },
    env: {
      ...models,
      RAILWAY_DOCKERFILE_PATH: 'backend/Dockerfile',
      APP_ENV: 'production',
      DATABASE_URL: database.env.DATABASE_URL,
      JWT_SECRET: ctx.shared.JWT_SECRET,
      CORS_ORIGINS: ctx.shared.CORS_ORIGINS,
      STORAGE_LOCAL_ROOT: '/data/uploads',
      LLM_PROVIDER: 'verda',
      VERDA_INFERENCE_API_KEY: ctx.shared.VERDA_INFERENCE_API_KEY,
      OLLAMA_BASE_URL: 'http://${{ollama.RAILWAY_PRIVATE_DOMAIN}}:11434',
    },
  });

  return project(ctx.projectName || 'InterviewPrep', { resources: [database, ollama, api, modelFiles, uploads] });
});
