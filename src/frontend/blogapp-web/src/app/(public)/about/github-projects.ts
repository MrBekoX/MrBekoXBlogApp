export const githubProfile = 'https://github.com/MrBekoX';

export const githubProjectGroups = [
  {
    title: 'Geliştirici araçları',
    projects: [
      {
        name: 'Causoryn',
        repository: 'Causoryn',
        description: 'Kod ilişkilerini yerelde çıkarır ve değişikliklerin etkisini düzenleme öncesi ve sonrası doğrular. Statik analiz için model çağrısı yapmaz.',
        technologies: 'TypeScript · MCP · SQLite',
      },
      {
        name: 'agentic-sdlc',
        repository: 'agentic-sdlc',
        description: 'Gereksinim yazma, planlama, test odaklı geliştirme ve güvenlik incelemesi için bir yazılım geliştirme beceri kütüphanesi.',
        technologies: 'Claude Code · Codex',
      },
      {
        name: 'Root Agent',
        repository: 'root-agent-skill-framework',
        description: 'Ajan ekiplerinde görev dağıtımı, ekip koordinasyonu ve teslim doğrulaması için beceri ve şablonlar.',
        technologies: 'Grok Bot',
      },
      {
        name: 'DSH Remote Control',
        repository: 'dsh-remote-control',
        description: 'DeepSeek Harness oturumlarını telefon veya tarayıcı üzerinden takip etmeye ve yönetmeye yarayan eklenti.',
        technologies: 'TypeScript · DeepSeek Harness',
      },
    ],
  },
  {
    title: 'Web ve servisler',
    projects: [
      {
        name: 'MrBekoXBlogApp',
        repository: 'MrBekoXBlogApp',
        description: 'Markdown yayıncılığı, anlık güncellemeler ve makale kaynaklarına dayalı yapay zekâ asistanı sunan blog platformu.',
        technologies: '.NET 10 · Next.js 16 · Python',
      },
      {
        name: 'LearnX.Microservices',
        repository: 'LearnX.Microservices',
        description: 'Katalog, sepet, indirim ve dosya yönetimini bağımsız servislere ayıran bir mikroservis örneği.',
        technologies: '.NET 10 · MongoDB · Redis · Docker Compose',
      },
    ],
  },
  {
    title: 'Mobil uygulamalar',
    projects: [
      {
        name: 'CardVault',
        repository: 'BusinessCardMobile',
        description: 'Kartvizitleri QR kodla tarayan, koleksiyonlara ayıran ve vCard olarak paylaşan, çevrimdışı çalışabilen uygulama.',
        technologies: 'React Native · Expo · Supabase',
      },
      {
        name: 'Adhan Time',
        repository: 'adhan-time',
        description: 'Namaz vakitleri, vakit bildirimleri ve kıble pusulasını bir araya getiren mobil uygulama.',
        technologies: 'React Native · Expo · Supabase',
      },
    ],
  },
] as const;
