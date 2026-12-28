// Pretends to be a game: the player is behind a pointer, and gold changes when we are told to.
#include <stdio.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <unistd.h>

struct Player { char padding[0x40]; int gold; float health; long long big; char name[16]; };
struct World { char padding[0x18]; struct Player *player; };
struct World *world;
volatile unsigned char code[8] = {0xDE, 0xAD, 0xBE, 0xEF, 0x13, 0x37, 0xCA, 0xFE};

// What every shot costs: mov eax, edi; sub eax, 0x11; ret. The nops are room for a hook
int shoot(int ammo);
__asm__(".text\n.globl shoot\n.type shoot, @function\nshoot:\n.byte 0x89, 0xF8, 0x83, 0xE8, 0x11, 0x90, 0x90, 0xC3\n.size shoot, 8\n");

int fixed = 4242;

int main(void)
{
    alarm(120); // never outlive a crashed test
    prctl(PR_SET_PTRACER, PR_SET_PTRACER_ANY); // the tests aren't our parent
    world = calloc(1, sizeof *world);
    world->player = calloc(1, sizeof *world->player);
    *world->player = (struct Player){.gold = 230799, .health = 87.5f, .big = 0x7E57ED0123456789, .name = "Wolf"};
    fixed++;
    printf("%p\n", (void *)&world->player->gold);
    fflush(stdout);
    char line[64];
    while (fgets(line, sizeof line, stdin)) {
        if (line[0] == 's') {
            printf("%d\n", shoot(1000));
        } else {
            world->player->gold = atoi(line);
            puts("ok");
        }
        fflush(stdout);
    }
    return 0;
}
