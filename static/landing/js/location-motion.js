const section = document.getElementById('ubicacion');
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

if (section && !reduceMotion.matches && 'IntersectionObserver' in window) {
  const title = section.querySelector('[data-location-title]');
  const titleLines = [...section.querySelectorAll('[data-location-title-line]')];
  const socialLinks = [...section.querySelectorAll('.location__social')];
  const revealTargets = [
    ...section.querySelectorAll('[data-location-reveal]'),
    ...socialLinks
  ];
  const lineCopy = titleLines.map((line) => line.textContent.trim());
  let hasPlayed = false;

  function revealDelay(target) {
    const socialIndex = socialLinks.indexOf(target);
    return target.dataset.locationDelay === undefined
      ? 530 + (socialIndex * 70)
      : Number(target.dataset.locationDelay);
  }

  revealTargets.forEach((target) => {
    target.style.setProperty('--location-reveal-delay', `${revealDelay(target)}ms`);
  });
  section.classList.add('location--prepared');

  function typeTitle() {
    titleLines.forEach((line) => { line.textContent = ''; });
    title.classList.add('location__title--typing');
    let lineIndex = 0;
    let characterIndex = 0;

    function write() {
      const line = titleLines[lineIndex];
      const text = lineCopy[lineIndex];
      line.textContent = text.slice(0, characterIndex + 1);
      characterIndex += 1;
      if (characterIndex < text.length) {
        window.setTimeout(write, 52);
      } else if (lineIndex < titleLines.length - 1) {
        lineIndex += 1;
        characterIndex = 0;
        window.setTimeout(write, 230);
      } else {
        window.setTimeout(() => title.classList.remove('location__title--typing'), 850);
      }
    }
    write();
  }

  const observer = new IntersectionObserver((entries) => {
    if (!entries.some((entry) => entry.isIntersecting) || hasPlayed) return;
    hasPlayed = true;
    observer.disconnect();
    section.classList.add('location--in-view');
    typeTitle();
  }, { threshold: .22 });

  observer.observe(section);
}
